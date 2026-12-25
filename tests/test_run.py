"""The full run, offline: fake job boards and Discord behind one HTTP client, and a fake Claude."""

import json

import anthropic
import httpx
import httpx2
import pytest

from role_radar import app, cli
from role_radar.judges import claude
from role_radar.models.summaries import EvaluateSummary, IngestSummary, NotifySummary
from role_radar.run import MAX_BOARDS_NAMED, RunSummary

WEBHOOK = "https://discord.example/api/webhooks/1/secret-token"
ARGS = ["run", "--companies", "companies.yaml", "--criteria", "criteria.yaml", "--db", "x.db"]


def posting(job_id: int) -> dict:
    return {
        "id": job_id,
        "title": "Data Engineer",
        "company_name": "Example Co",
        "location": {"name": "Remote"},
        "absolute_url": f"https://example.com/jobs/{job_id}",
        "content": "Python",
        "first_published": "2026-01-01T00:00:00Z",
    }


class World:
    """Everything outside the app. The board named "broken" does not exist."""

    def __init__(self) -> None:
        self.messages: list[str] = []
        self.discord_status = 204
        self.claude_status = 200

    def http(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "discord.example":
            self.messages.append(json.loads(request.content)["content"])
            return httpx.Response(self.discord_status)
        if "/broken/" in request.url.path:
            return httpx.Response(404)
        return httpx.Response(200, json={"jobs": [posting(1), posting(2)]})

    def claude(self, request: httpx2.Request) -> httpx2.Response:
        if self.claude_status != 200:
            body = {"type": "error", "error": {"type": "api_error", "message": "nope"}}
            return httpx2.Response(self.claude_status, json=body)
        verdict = {"match": True, "score": 80, "reason": "Fits."}
        return httpx2.Response(
            200,
            json={
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": claude.MODEL,
                "content": [{"type": "text", "text": json.dumps(verdict)}],
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": 1, "output_tokens": 1},
            },
        )


@pytest.fixture
def world(tmp_path, monkeypatch) -> World:
    world = World()
    # Kept before patching: each stage opens and closes a client of its own.
    http_client, claude_client = httpx.Client, anthropic.Anthropic
    monkeypatch.setattr(
        app.httpx,
        "Client",
        lambda **kwargs: http_client(transport=httpx.MockTransport(world.http)),
    )
    monkeypatch.setattr(
        app.anthropic,
        "Anthropic",
        lambda: claude_client(
            api_key="test",
            max_retries=0,
            http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(world.claude)),
        ),
    )
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    monkeypatch.setattr(cli.os, "environ", {"DISCORD_WEBHOOK_URL": WEBHOOK})
    monkeypatch.chdir(tmp_path)
    (tmp_path / "companies.yaml").write_text("greenhouse: [example]\n", encoding="utf-8")
    (tmp_path / "criteria.yaml").write_text("titles: [data engineer]\n", encoding="utf-8")
    return world


def test_run_does_every_stage_and_reports_each_time(world):
    assert cli.main(ARGS) == 0
    assert len(world.messages) == 3
    assert world.messages[-1] == "Run finished: 2 new jobs, 2 evaluated, 2 sent."
    assert cli.main(ARGS) == 0
    assert world.messages[3:] == ["Run finished: 0 new jobs, 0 evaluated, 0 sent."]


def test_failed_board_does_not_stop_later_stages(world, tmp_path):
    (tmp_path / "companies.yaml").write_text("greenhouse: [broken, example]\n", encoding="utf-8")
    assert cli.main(ARGS) == 1
    assert "2 evaluated, 2 sent" in world.messages[-1]
    assert "1 board had problems \\(greenhouse/broken\\)" in world.messages[-1]


@pytest.mark.parametrize("stage", ["ingest", "evaluate", "notify"])
def test_crashed_stage_is_reported_and_does_not_stop_the_rest(world, monkeypatch, capsys, stage):
    def crash(*args):
        raise RuntimeError("bug")

    monkeypatch.setattr(app, stage, crash)
    assert cli.main(ARGS) == 1
    assert f"Problems: {stage} crashed." in world.messages[-1]
    assert "RuntimeError: bug" in capsys.readouterr().out


def test_evaluation_that_gives_up_early_says_how_many_were_not_tried(world):
    world.claude_status = 401
    assert cli.main(ARGS) == 1
    assert "0 evaluated, 0 sent. Problems: 1 evaluation failed, 1 not tried." in world.messages[-1]


def test_status_that_cannot_be_sent_fails_the_run(world, capsys):
    cli.main(ARGS)
    world.discord_status = 404
    assert cli.main(ARGS) == 1
    out = capsys.readouterr().out
    assert "status message: FAILED: Discord answered 404" in out
    assert "secret-token" not in out


@pytest.mark.parametrize("missing", ["companies.yaml", "criteria.yaml"])
def test_missing_config_stops_the_run_before_any_stage(world, tmp_path, capsys, missing):
    (tmp_path / missing).unlink()
    assert cli.main(ARGS) == 2
    assert f"{missing} not found" in capsys.readouterr().out
    assert not (tmp_path / "x.db").exists()
    assert len(world.messages) == 1
    assert "Run could not start" in world.messages[0]


@pytest.mark.parametrize("name", ["companies.yaml", "criteria.yaml"])
def test_invalid_config_is_reported_without_quoting_it(world, tmp_path, capsys, name):
    (tmp_path / name).write_text("private-detail: [x]\n", encoding="utf-8")
    assert cli.main(ARGS) == 2
    assert "private-detail" in capsys.readouterr().out
    assert len(world.messages) == 1
    assert "Run could not start" in world.messages[0]
    assert "private" not in world.messages[0]


def test_bad_config_still_exits_with_2_when_discord_is_down(world, tmp_path, capsys):
    (tmp_path / "criteria.yaml").unlink()
    world.discord_status = 404
    assert cli.main(ARGS) == 2
    assert "criteria.yaml not found" in capsys.readouterr().out


def test_status_names_only_the_first_failed_boards():
    boards = tuple(f"ashby/b{number}" for number in range(MAX_BOARDS_NAMED + 2))
    summary = RunSummary(
        ingest=IngestSummary(boards=20, new=1, failed_boards=boards),
        evaluate=EvaluateSummary(evaluated=0, matched=0, failed=0, not_tried=0),
        notify=NotifySummary(sent=0, failed=1, not_tried=3, too_old=0),
    )
    text = summary.describe()
    assert text.startswith("Run finished: 1 new job, 0 evaluated, 0 sent. Problems: 12 boards")
    assert "ashby/b9 and 2 more); 1 match message failed, 3 not tried." in text
    assert "b10" not in text
