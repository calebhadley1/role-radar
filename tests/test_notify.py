"""Tests run offline against a fake Discord webhook."""

import json
import logging
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from role_radar import app, cli
from role_radar.channels import discord
from role_radar.failures import MAX_CONSECUTIVE_FAILURES
from role_radar.models.criteria import Criteria
from role_radar.models.jobs import FetchResult, Job, Match
from role_radar.models.summaries import NotifySummary
from role_radar.notify import Notifier
from role_radar.storage import Store

WEBHOOK = "https://discord.example/api/webhooks/1/secret-token"


def job(job_id: str, title: str = "Data Engineer", description: str = "Python") -> Job:
    return Job(
        source="greenhouse",
        board="example",
        external_id=job_id,
        title=title,
        company="Example Co",
        location="Remote",
        url=f"https://example.com/jobs/{job_id}",
        description=description,
        raw={"id": job_id},
    )


def add(db, *jobs: Job) -> None:
    ids = {item.external_id for item in jobs}
    result = FetchResult(jobs=list(jobs), listed_ids=ids, errors=[])
    db.save_board("greenhouse", "example", result)


def judge(db, job_id: str, matched: bool = True, score: int = 80) -> None:
    pending = {row.external_id: row for row in db.unevaluated_jobs()}
    db.save_evaluation(pending[job_id], "model", matched, score, "Fits.")


class FakeDiscord:
    """Gives the queued responses in order, then accepts, and records each message."""

    def __init__(self, *responses: httpx.Response | Exception) -> None:
        self.responses = list(responses)
        self.messages: list[dict] = []
        self.urls: list[httpx.URL] = []
        self.client = httpx.Client(transport=httpx.MockTransport(self.handle))

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.messages.append(json.loads(request.content))
        self.urls.append(request.url)
        response = self.responses.pop(0) if self.responses else httpx.Response(204)
        if isinstance(response, Exception):
            raise response
        return response


@pytest.fixture(autouse=True)
def waits(monkeypatch) -> list[float]:
    waits: list[float] = []
    monkeypatch.setattr("time.sleep", waits.append)
    return waits


def send(db, fake: FakeDiscord, webhook_url: str = WEBHOOK, max_age: int | None = None) -> int:
    criteria = Criteria(titles=["any"], max_posting_age_days=max_age)
    return Notifier(db, discord.DiscordChannel(fake.client, webhook_url), criteria).run().failed


def two_matches(db) -> None:
    add(db, job("1", "First"), job("2", "Second"))
    judge(db, "1", score=90)
    judge(db, "2", score=60)


def test_matches_are_sent_once_best_first(db):
    add(db, job("1", "Low"), job("2", "High"), job("3", "No"))
    judge(db, "1", score=60)
    judge(db, "2", score=90)
    judge(db, "3", matched=False)
    fake = FakeDiscord()
    assert send(db, fake) == 0
    assert send(db, fake) == 0
    first, second = (message["content"] for message in fake.messages)
    assert "High" in first and "Low" in second
    assert "Example Co · Remote\nFits.\nhttps://example.com/jobs/2" in first


def test_closed_and_outdated_verdicts_are_not_sent(db):
    add(db, job("1"), job("2"))
    judge(db, "1")
    judge(db, "2")
    add(db, job("2", description="Changed"))
    fake = FakeDiscord()
    send(db, fake)
    assert fake.messages == []


def two_ages(db) -> None:
    now = datetime.now(UTC)
    for job_id, days in (("new", 6.9), ("old", 7.1)):
        posted_at = (now - timedelta(days=days)).isoformat()
        posted = job(job_id, job_id).model_copy(update={"posted_at": posted_at})
        result = FetchResult(jobs=[posted], listed_ids={"new", "old"}, errors=[])
        db.save_board("greenhouse", "example", result)
        judge(db, job_id)


def test_matches_past_the_age_limit_are_not_sent(db, log):
    two_ages(db)
    fake = FakeDiscord()
    assert send(db, fake, max_age=7) == 0
    assert ["new" in message["content"] for message in fake.messages] == [True]
    assert "1 skipped as too old" in log()


def test_a_changed_posting_is_not_announced_again(db):
    add(db, job("1"))
    judge(db, "1")
    fake = FakeDiscord()
    send(db, fake)
    add(db, job("1", description="Changed"))
    judge(db, "1")
    send(db, fake)
    assert len(fake.messages) == 1


def test_posting_text_cannot_ping_or_disguise_links(db):
    add(db, job("1", "@everyone [Apply](https://bad.example)\nnow" + "x" * 3000))
    judge(db, "1")
    fake = FakeDiscord()
    send(db, fake)
    message = fake.messages[0]
    assert message["allowed_mentions"] == {"parse": []}
    assert message["flags"] == discord.SUPPRESS_EMBEDS
    assert "\\[Apply\\]\\(https:\u200b//bad.example\\) now" in message["content"]
    assert len(message["content"]) <= 2000


def test_discord_is_asked_to_confirm_each_message(db):
    add(db, job("1"))
    judge(db, "1")
    fake = FakeDiscord()
    send(db, fake, WEBHOOK + "?thread_id=5")
    assert dict(fake.urls[0].params) == {"thread_id": "5", "wait": "true"}


def test_escaped_fields_stay_within_the_message_limit():
    match = Match(
        source="greenhouse",
        board="example",
        external_id="1",
        title="-" * 500,
        company="[" * 500,
        location="x" + "(" * 500,
        url="https://example.com/" + "a" * (discord.MAX_URL_LENGTH - 20),
        description="",
        posted_at=None,
        content_hash="",
        first_seen_at="",
        score=100,
        reason="*" * 900,
    )
    message = discord.format_match(match)
    assert len(message) <= 2000
    assert message.endswith(match.url)
    # No field may end in half an escape pair.
    assert "\\…" not in message


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://ok.example/a_(b)[c]", "https://ok.example/a_%28b%29%5Bc%5D"),
        ("https://ok.example/1 [Apply](https://bad.example)", None),
        ("https://ok.example/\n2", None),
        ("javascript:alert(1)", None),
        ("https://ok.example/" + "a" * discord.MAX_URL_LENGTH, None),
    ],
    ids=["brackets", "disguised-link", "newline", "not-http", "too-long"],
)
def test_job_url_is_made_safe_or_left_out(db, url, expected):
    add(db, job("1").model_copy(update={"url": url}))
    judge(db, "1")
    fake = FakeDiscord()
    send(db, fake)
    last = fake.messages[0]["content"].splitlines()[-1]
    assert last == (expected or "(link left out: not a usable URL)")


def test_rate_limit_is_waited_out(db, waits):
    add(db, job("1"))
    judge(db, "1")
    fake = FakeDiscord(httpx.Response(429, headers={"Retry-After": "2.5"}))
    assert send(db, fake) == 0
    assert len(fake.messages) == 2
    assert waits == [2.5]


@pytest.mark.parametrize(
    "failure",
    [
        httpx.Response(401),
        httpx.Response(404),
    ],
    ids=["unauthorized", "deleted-webhook"],
)
def test_broken_webhook_stops_and_everything_is_retried(db, log, failure):
    two_matches(db)
    fake = FakeDiscord(failure)
    assert send(db, fake) == 1
    assert len(fake.messages) == 1
    out = log()
    assert "1 failed, 1 not tried" in out
    assert "secret-token" not in out
    assert send(db, FakeDiscord()) == 0
    assert db.unnotified_matches() == []


def test_persistent_rate_limit_stops_the_run(db):
    two_matches(db)
    fake = FakeDiscord(*[httpx.Response(429) for _ in range(discord.MAX_ATTEMPTS)])
    assert send(db, fake) == 1
    assert len(fake.messages) == discord.MAX_ATTEMPTS


@pytest.mark.parametrize(
    "failure",
    [
        httpx.Response(502),
        httpx.ConnectError(f"cannot reach {WEBHOOK}"),
        httpx.ConnectTimeout(f"cannot reach {WEBHOOK}"),
    ],
    ids=["server-error", "network", "connect-timeout"],
)
def test_brief_outage_is_retried(db, waits, failure):
    add(db, job("1"))
    judge(db, "1")
    fake = FakeDiscord(failure)
    assert send(db, fake) == 0
    assert len(fake.messages) == 2
    assert waits == [2]


def test_unreachable_discord_stops_the_run(db, log):
    two_matches(db)
    error = httpx.ConnectError(f"cannot reach {WEBHOOK}")
    fake = FakeDiscord(*[error] * discord.MAX_ATTEMPTS)
    assert send(db, fake) == 1
    assert len(fake.messages) == discord.MAX_ATTEMPTS
    out = log()
    assert "1 failed, 1 not tried" in out
    assert "secret-token" not in out


@pytest.mark.parametrize(
    ("make_failure", "attempts"),
    [
        (lambda: httpx.Response(403), 1),
        (lambda: httpx.Response(500), discord.MAX_ATTEMPTS),
        (lambda: httpx.ReadTimeout("no answer"), 1),
    ],
    ids=["forbidden", "server-error", "no-answer"],
)
def test_one_failing_message_does_not_block_the_rest(db, make_failure, attempts):
    two_matches(db)
    fake = FakeDiscord(*[make_failure() for _ in range(attempts)])
    assert send(db, fake) == 1
    assert [row.external_id for row in db.unnotified_matches()] == ["1"]


def test_failures_in_a_row_stop_the_run(db, log):
    count = MAX_CONSECUTIVE_FAILURES + 1
    add(db, *[job(str(number)) for number in range(count)])
    for number in range(count):
        judge(db, str(number))
    fake = FakeDiscord(*[httpx.Response(403) for _ in range(count)])
    assert send(db, fake) == MAX_CONSECUTIVE_FAILURES
    assert len(fake.messages) == MAX_CONSECUTIVE_FAILURES
    assert "1 not tried" in log()


def test_rejected_message_does_not_stop_the_rest(db):
    two_matches(db)
    assert send(db, FakeDiscord(httpx.Response(400))) == 1
    assert [row.external_id for row in db.unnotified_matches()] == ["1"]


@pytest.mark.parametrize("url", [None, "", "http://discord.example/hook", "secret-token"])
def test_command_needs_an_https_webhook(tmp_path, monkeypatch, capsys, url):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli.os, "environ", {} if url is None else {"DISCORD_WEBHOOK_URL": url})
    assert cli.main(["notify", "--db", "x.db"]) == 2
    out = capsys.readouterr().out
    assert "DISCORD_WEBHOOK_URL" in out
    assert "secret-token" not in out


def test_notify_command_reads_the_env_file_and_the_age_limit(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text(f"DISCORD_WEBHOOK_URL={WEBHOOK}\n", encoding="utf-8")
    (tmp_path / "criteria.yaml").write_text(
        "titles: [data engineer]\nmax_posting_age_days: 7\n", encoding="utf-8"
    )
    monkeypatch.setattr(cli.os, "environ", {})
    with Store(tmp_path / "x.db") as db:
        two_ages(db)
    fake = FakeDiscord()
    monkeypatch.setattr(app.httpx, "Client", lambda **kwargs: fake.client)
    assert cli.main(["notify", "--criteria", "criteria.yaml", "--db", "x.db"]) == 0
    assert len(fake.messages) == 1


def test_webhook_url_is_not_logged(tmp_path, monkeypatch, caplog):
    with Store(tmp_path / "x.db") as db:
        two_matches(db)
    fake = FakeDiscord(httpx.Response(204), httpx.Response(404))
    monkeypatch.setattr(app.httpx, "Client", lambda **kwargs: fake.client)
    # As under a runtime that logs everything.
    caplog.set_level(logging.DEBUG)
    summary = app.notify(tmp_path / "x.db", Criteria(titles=["any"]), WEBHOOK)
    assert summary == NotifySummary(sent=1, failed=1, not_tried=0, too_old=0)
    assert "Discord answered 404" in caplog.text
    assert "secret-token" not in caplog.text


def test_notify_command_needs_the_criteria_file(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli.os, "environ", {"DISCORD_WEBHOOK_URL": WEBHOOK})
    assert cli.main(["notify", "--criteria", "missing.yaml", "--db", "x.db"]) == 2
    assert "missing.yaml not found" in capsys.readouterr().out
