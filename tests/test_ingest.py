"""Tests run offline against a fake Greenhouse API."""

import json
import sqlite3

import httpx
import pytest

from role_radar import cli, ingest, storage
from role_radar.sources import SOURCES, greenhouse


def posting(job_id: int, title: str = "Data Engineer", **extra) -> dict:
    return {
        "id": job_id,
        "title": title,
        "company_name": "Example Co",
        "location": {"name": "Remote"},
        "absolute_url": f"https://example.com/jobs/{job_id}",
        "content": (
            "&lt;p&gt;Build &amp;amp; run pipelines.&lt;/p&gt;"
            "&lt;ul&gt;&lt;li&gt;Python&lt;/li&gt;&lt;/ul&gt;"
        ),
        "first_published": "2026-01-01T00:00:00Z",
        **extra,
    }


def client_returning(jobs: list[dict], status: int = 200) -> httpx.Client:
    transport = httpx.MockTransport(lambda request: httpx.Response(status, json={"jobs": jobs}))
    return httpx.Client(transport=transport)


@pytest.fixture
def connection(tmp_path):
    connection = storage.connect(tmp_path / "test.db")
    yield connection
    connection.close()


def ingest_once(connection, jobs):
    result = greenhouse.fetch("example", client_returning(jobs))
    return storage.save(connection, "greenhouse", "example", result)


def test_description_is_converted_to_plain_text():
    job = greenhouse.parse_job("example", posting(1))
    assert job.description == "Build & run pipelines.\nPython"


@pytest.mark.parametrize(
    ("published", "stored"),
    [
        ("2026-01-01T00:00:00-05:00", "2026-01-01T00:00:00-05:00"),
        ("2026-01-01T00:00:00Z", "2026-01-01T00:00:00+00:00"),
        ("2026-01-01T00:00:00", None),
        ("last week", None),
        ("", None),
        (None, None),
    ],
    ids=["offset", "utc", "no-time-zone", "not-a-date", "empty", "null"],
)
def test_only_a_usable_posting_date_is_stored(connection, published, stored):
    ingest_once(connection, [posting(1, first_published=published)])
    assert connection.execute("SELECT posted_at FROM jobs").fetchall() == [(stored,)]


def test_new_unchanged_changed_closed_and_reopened(connection):
    assert ingest_once(connection, [posting(1), posting(2)]) == storage.Counts(new=2)
    assert ingest_once(connection, [posting(1), posting(2)]) == storage.Counts(unchanged=2)
    assert ingest_once(connection, [posting(1, "Staff Data Engineer")]) == storage.Counts(
        changed=1, closed=1
    )
    assert ingest_once(connection, [posting(1, "Staff Data Engineer"), posting(2)]) == (
        storage.Counts(unchanged=2)
    )
    open_jobs = connection.execute("SELECT COUNT(*) FROM jobs WHERE closed_at IS NULL")
    assert open_jobs.fetchone()[0] == 2
    versions = connection.execute("SELECT COUNT(*) FROM postings WHERE external_id = '1'")
    assert versions.fetchone()[0] == 2


def test_timestamp_only_update_is_not_a_change(connection):
    ingest_once(connection, [posting(1, updated_at="2026-01-01")])
    assert ingest_once(connection, [posting(1, updated_at="2026-02-02")]).unchanged == 1


def test_unparseable_posting_is_skipped_but_not_closed(connection):
    ingest_once(connection, [posting(1)])
    broken = posting(1)
    del broken["title"]
    result = greenhouse.fetch("example", client_returning([broken]))
    assert len(result.errors) == 1
    assert storage.save(connection, "greenhouse", "example", result).closed == 0


def test_failed_board_leaves_stored_jobs_open(connection):
    ingest_once(connection, [posting(1)])
    failures = ingest.run(connection, [("greenhouse", "example")], client_returning([], 404))
    assert failures == 1
    closed = connection.execute("SELECT closed_at FROM jobs").fetchone()[0]
    assert closed is None


def test_storage_error_does_not_stop_later_boards(connection, monkeypatch):
    save = storage.save

    def failing_save(connection, source, board, result):
        if board == "one":
            raise sqlite3.OperationalError("database is locked")
        return save(connection, source, board, result)

    monkeypatch.setattr(storage, "save", failing_save)
    boards = [("greenhouse", "one"), ("greenhouse", "two")]
    assert ingest.run(connection, boards, client_returning([posting(1)]), pause=0) == 1
    assert connection.execute("SELECT board FROM jobs").fetchall() == [("two",)]


@pytest.mark.parametrize(
    "bad",
    [{"title": "\ud800"}, {"title": "  "}, {"content": ""}],
    ids=["surrogate", "blank-title", "empty-content"],
)
def test_bad_posting_is_skipped_and_the_rest_are_stored(connection, bad):
    ingest_once(connection, [posting(1)])
    body = json.dumps({"jobs": [{**posting(1), **bad}, posting(2)]})
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=body.encode()))
    client = httpx.Client(transport=transport)
    assert ingest.run(connection, [("greenhouse", "example")], client) == 1
    rows = connection.execute(
        "SELECT external_id, title, description, closed_at FROM jobs ORDER BY external_id"
    ).fetchall()
    text = "Build & run pipelines.\nPython"
    assert rows == [("1", "Data Engineer", text, None), ("2", "Data Engineer", text, None)]


@pytest.mark.parametrize(
    "body",
    ["<html>", "{}", "[]", '{"jobs": {}}', '{"jobs": ""}', '{"jobs": null}'],
)
def test_malformed_response_fails_the_board_and_closes_nothing(connection, body):
    ingest_once(connection, [posting(1)])
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=body.encode()))
    client = httpx.Client(transport=transport)
    assert ingest.run(connection, [("greenhouse", "example")], client) == 1
    assert connection.execute("SELECT closed_at FROM jobs").fetchone()[0] is None


def test_duplicate_job_id_is_counted_once_as_new(connection):
    assert ingest_once(connection, [posting(7), posting(7)]) == storage.Counts(new=1, unchanged=1)


def test_reverted_posting_is_the_latest_raw_version(connection):
    for metadata in ["a", "b", "a"]:
        ingest_once(connection, [posting(1, metadata=metadata)])
    latest = connection.execute("SELECT raw_json FROM postings ORDER BY fetched_at DESC").fetchone()
    assert json.loads(latest[0])["metadata"] == "a"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("- one\n", "valid dictionary"),
        ("greenhouse: one\n", "valid list"),
        ("greenhouse:\n  - one\ngreenhouse:\n  - two\n", "duplicate key"),
    ],
)
def test_load_companies_rejects_bad_files(tmp_path, text, message):
    path = tmp_path / "companies.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        ingest.load_companies(path)


def test_missing_companies_file_exits_with_2(tmp_path, capsys):
    path = tmp_path / "missing.yaml"
    assert cli.main(["ingest", "--companies", str(path), "--db", str(tmp_path / "x.db")]) == 2
    assert "not found" in capsys.readouterr().out


@pytest.mark.parametrize(("status", "code"), [(200, 0), (404, 1)])
def test_exit_status_reports_board_failures(tmp_path, monkeypatch, status, code):
    path = tmp_path / "companies.yaml"
    path.write_text("greenhouse:\n  - one\n", encoding="utf-8")
    client = client_returning([], status)
    monkeypatch.setattr(cli.httpx, "Client", lambda **kwargs: client)
    assert cli.main(["ingest", "--companies", str(path), "--db", str(tmp_path / "x.db")]) == code


def test_parser_assertion_skips_only_that_posting(monkeypatch):
    feed = greenhouse._TextExtractor.feed

    def failing_feed(parser, data):
        if "<![x" in data:
            raise AssertionError("unknown status keyword")
        feed(parser, data)

    monkeypatch.setattr(greenhouse._TextExtractor, "feed", failing_feed)
    result = greenhouse.fetch("example", client_returning([posting(1, content="<![x"), posting(2)]))
    assert [job.external_id for job in result.jobs] == ["2"]
    assert result.listed_ids == {"1", "2"}
    assert len(result.errors) == 1


@pytest.mark.parametrize("missing", [True, False], ids=["absent", "null"])
def test_missing_content_keeps_the_stored_description(connection, missing):
    ingest_once(connection, [posting(1)])
    broken = posting(1, content=None)
    if missing:
        del broken["content"]
    client = client_returning([broken, posting(2)])
    assert ingest.run(connection, [("greenhouse", "example")], client) == 1
    stored = connection.execute("SELECT description FROM jobs WHERE external_id = '1'")
    assert stored.fetchone()[0] == "Build & run pipelines.\nPython"


def test_script_and_style_text_is_dropped():
    content = "<style>p {}</style><p>Visible</p><script>hidden()</script>After"
    assert greenhouse.html_to_text(content) == "Visible\nAfter"


@pytest.mark.parametrize("failure", [429, 500, httpx.ConnectError("down")])
@pytest.mark.parametrize("failed_attempts", [1, greenhouse.ATTEMPTS])
def test_transient_failures_are_retried(monkeypatch, failure, failed_attempts):
    pauses: list[float] = []
    monkeypatch.setattr(greenhouse.time, "sleep", pauses.append)
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) > failed_attempts:
            return httpx.Response(200, json={"jobs": []})
        if isinstance(failure, Exception):
            raise failure
        return httpx.Response(failure)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    if failed_attempts == greenhouse.ATTEMPTS:
        with pytest.raises(httpx.HTTPError):
            greenhouse.fetch("example", client)
        assert len(calls) == greenhouse.ATTEMPTS
        assert pauses == [2, 4]
    else:
        assert greenhouse.fetch("example", client).jobs == []
        assert len(calls) == 2
        assert pauses == [2]


def test_client_error_is_not_retried(monkeypatch):
    pauses: list[float] = []
    monkeypatch.setattr(greenhouse.time, "sleep", pauses.append)
    with pytest.raises(httpx.HTTPStatusError):
        greenhouse.fetch("example", client_returning([], 404))
    assert pauses == []


@pytest.mark.parametrize("entry", ["", '""', "123"])
def test_load_companies_rejects_bad_board_names(tmp_path, entry):
    path = tmp_path / "companies.yaml"
    path.write_text(f"greenhouse:\n  - {entry}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="valid string|at least 1 character"):
        ingest.load_companies(path)


def test_board_name_cannot_alter_the_url():
    with pytest.raises(ValueError):
        greenhouse.fetch("../other", client_returning([]))


def test_load_companies(tmp_path):
    path = tmp_path / "companies.yaml"
    path.write_text("greenhouse:\n  - one\n  - two\n", encoding="utf-8")
    assert ingest.load_companies(path) == [("greenhouse", "one"), ("greenhouse", "two")]
    path.write_text("unknown:\n  - one\n", encoding="utf-8")
    with pytest.raises(ValueError):
        ingest.load_companies(path)


def test_every_source_can_be_configured():
    assert set(ingest.Companies.model_fields) == set(SOURCES)


@pytest.mark.parametrize("text", ["", "# nothing yet\n", "greenhouse: []\n"])
def test_file_without_companies_exits_with_2(tmp_path, capsys, text):
    path = tmp_path / "companies.yaml"
    path.write_text(text, encoding="utf-8")
    assert cli.main(["ingest", "--companies", str(path), "--db", str(tmp_path / "x.db")]) == 2
    assert "lists no companies" in capsys.readouterr().out


def test_board_fails_when_no_posting_can_be_parsed(connection):
    ingest_once(connection, [posting(1)])
    renamed = posting(1)
    renamed["name"] = renamed.pop("title")
    assert ingest.run(connection, [("greenhouse", "example")], client_returning([renamed])) == 1


def test_empty_board_is_not_a_failure(connection):
    assert ingest.run(connection, [("greenhouse", "example")], client_returning([])) == 0


@pytest.mark.parametrize("bad_entry", [None, "text", {"title": "No ID"}])
def test_entry_without_id_is_skipped_and_closes_nothing(connection, bad_entry):
    ingest_once(connection, [posting(1), posting(2)])
    client = client_returning([posting(1), bad_entry])
    result = greenhouse.fetch("example", client)
    assert len(result.errors) == 1
    counts = storage.save(connection, "greenhouse", "example", result)
    assert counts == storage.Counts(unchanged=1)


def test_bad_entry_does_not_stop_later_boards(connection):
    boards = [("greenhouse", "one"), ("greenhouse", "two")]
    assert ingest.run(connection, boards, client_returning([None]), pause=0) == 2


def test_raw_only_change_is_kept_without_counting_as_changed(connection):
    ingest_once(connection, [posting(1, metadata="remote", updated_at="2026-01-01")])
    ingest_once(connection, [posting(1, metadata="remote", updated_at="2026-02-02")])
    assert ingest_once(connection, [posting(1, metadata="onsite")]).unchanged == 1
    rows = connection.execute("SELECT raw_json FROM postings ORDER BY rowid").fetchall()
    assert [json.loads(raw)["metadata"] for (raw,) in rows] == ["remote", "onsite"]


def test_malformed_yaml_is_reported_without_a_traceback(tmp_path, capsys):
    path = tmp_path / "companies.yaml"
    path.write_text("greenhouse:\n  - one\n - two\n", encoding="utf-8")
    assert cli.main(["ingest", "--companies", str(path), "--db", str(tmp_path / "x.db")]) == 2
    assert "invalid YAML" in capsys.readouterr().out


@pytest.mark.parametrize("others", [[], [posting(1)]], ids=["all-skipped", "some-skipped"])
def test_skipped_posting_cannot_add_lines_or_escape_codes(connection, capsys, others):
    bad = posting(2, id="2\nFORGED\x1b[2J", title="")
    ingest.run(connection, [("greenhouse", "example")], client_returning([*others, bad]))
    out = capsys.readouterr().out
    assert "\x1b" not in out
    assert "\nFORGED" not in out
