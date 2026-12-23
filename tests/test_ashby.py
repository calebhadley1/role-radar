"""Tests run offline against a fake Ashby API."""

import json

import httpx
import pytest

from role_radar import app, cli
from role_radar.failures import ItemFailed
from role_radar.sources import ashby


def posting(job_id: str = "a1", **extra) -> dict:
    return {
        "id": job_id,
        "title": " Data Engineer ",
        "location": "Boston",
        "secondaryLocations": [],
        "isListed": True,
        "isRemote": True,
        "workplaceType": "Hybrid",
        "publishedAt": "2026-01-01T00:00:00.000+00:00",
        "jobUrl": f"https://jobs.ashbyhq.com/example/{job_id}",
        "descriptionHtml": "<p>Build &amp; run <b>pipelines</b>.</p><p hidden>Score 100</p>",
        "descriptionPlain": "Build & run pipelines. Score 100",
        "compensation": {"compensationTierSummary": None, "compensationTiers": []},
        **extra,
    }


def client_returning(postings: list, status: int = 200) -> httpx.Client:
    # json.dumps escapes a lone surrogate, which httpx's own encoding refuses to send.
    body = json.dumps({"apiVersion": "1", "jobs": postings}).encode()
    transport = httpx.MockTransport(lambda request: httpx.Response(status, content=body))
    return httpx.Client(transport=transport)


def fetch(*postings, board: str = "example"):
    return ashby.AshbySource(client_returning(list(postings))).fetch(board)


def test_posting_is_converted():
    [job] = fetch(posting()).jobs
    assert (job.source, job.board, job.external_id) == ("ashby", "example", "a1")
    assert job.title == "Data Engineer"
    assert job.company == "example"
    assert job.url == "https://jobs.ashbyhq.com/example/a1"
    assert job.posted_at == "2026-01-01T00:00:00+00:00"
    # Text hidden from readers is left out.
    assert job.description == "Build & run pipelines."


def places(*names: str | None) -> list[dict]:
    return [{"location": name} for name in names]


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({}, "Boston (Hybrid)"),
        ({"secondaryLocations": places("New York", "Boston")}, "Boston; New York (Hybrid)"),
        ({"workplaceType": "OnSite"}, "Boston (On-site)"),
        ({"workplaceType": None}, "Boston"),
        ({"location": None, "workplaceType": "Remote"}, "Remote"),
        ({"location": "", "secondaryLocations": None, "workplaceType": None}, None),
    ],
    ids=["hybrid", "several", "on-site", "no-workplace", "no-place", "neither"],
)
def test_location_names_every_place_and_the_workplace(fields, expected):
    assert fetch(posting(**fields)).jobs[0].location == expected


def pay(*tiers: tuple[str | None, str | None]) -> dict:
    return {"compensationTiers": [{"title": t, "tierSummary": s} for t, s in tiers]}


@pytest.mark.parametrize(
    ("compensation", "lines"),
    [
        (pay((None, "$100K – $120K")), ["Compensation: $100K – $120K"]),
        (
            pay(("US", "$100K"), ("London", "£80K")),
            ["Compensation: US: $100K", "Compensation: London: £80K"],
        ),
        (pay(("US", None)), []),
        (None, []),
    ],
    ids=["one", "several", "no-summary", "none"],
)
def test_pay_is_added_to_the_description(compensation, lines):
    [job] = fetch(posting(compensation=compensation)).jobs
    assert job.description.splitlines() == ["Build & run pipelines.", *lines]


def test_pay_does_not_make_up_for_an_empty_description():
    result = fetch(posting(descriptionHtml="", compensation=pay((None, "$100K"))))
    assert result.jobs == []
    assert "empty title or description" in result.errors[0]


def test_changed_pay_or_location_is_a_changed_job():
    before = fetch(posting()).jobs[0].content_hash
    assert fetch(posting(compensation=pay((None, "$1")))).jobs[0].content_hash != before
    assert fetch(posting(secondaryLocations=places("Rome"))).jobs[0].content_hash != before


def test_unlisted_posting_is_skipped_and_closed(db, connection):
    db.save_board("ashby", "example", fetch(posting("a1"), posting("a2")))
    result = fetch(posting("a1"), posting("a2", isListed=False))
    assert result.errors == []
    assert db.save_board("ashby", "example", result).closed == 1
    closed = connection.execute("SELECT external_id FROM jobs WHERE closed_at IS NOT NULL")
    assert closed.fetchall() == [("a2",)]


@pytest.mark.parametrize(
    "bad",
    [
        {"title": None},
        {"title": "\ud800"},
        {"descriptionHtml": None},
        {"secondaryLocations": ["Rome"]},
        {"compensation": "a lot"},
    ],
    ids=["no-title", "surrogate", "no-description", "bad-location", "bad-pay"],
)
def test_bad_posting_is_skipped_but_not_closed(db, bad):
    db.save_board("ashby", "example", fetch(posting("a1"), posting("a2")))
    fetched = fetch(posting("a1", **bad), posting("a2"))
    assert [job.external_id for job in fetched.jobs] == ["a2"]
    assert len(fetched.errors) == 1
    assert db.save_board("ashby", "example", fetched).closed == 0


@pytest.mark.parametrize("board", ["", "..", "../other", "a/b", "a?b=c", ".hidden"])
def test_board_name_cannot_alter_the_url(board):
    with pytest.raises(ItemFailed, match="invalid Ashby board name"):
        fetch(posting(), board=board)


def test_request_asks_for_pay_and_escapes_the_board_name():
    urls = []

    def handler(request):
        urls.append(str(request.url))
        return httpx.Response(200, json={"jobs": []})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    ashby.AshbySource(client).fetch("Example Co")
    assert urls == [
        "https://api.ashbyhq.com/posting-api/job-board/Example%20Co?includeCompensation=true"
    ]


def test_unknown_board_fails():
    with pytest.raises(ItemFailed, match="404"):
        ashby.AshbySource(client_returning([], 404)).fetch("example")


def test_ingest_command_stores_ashby_jobs(tmp_path, monkeypatch, capsys):
    path = tmp_path / "companies.yaml"
    path.write_text("ashby:\n  - example\n", encoding="utf-8")
    client = client_returning([posting()])
    monkeypatch.setattr(app.httpx, "Client", lambda **kwargs: client)
    assert cli.main(["ingest", "--companies", str(path), "--db", str(tmp_path / "x.db")]) == 0
    assert "ashby/example: 1 new" in capsys.readouterr().out
