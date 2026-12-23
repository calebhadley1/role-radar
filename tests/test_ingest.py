"""Tests run offline against a fake Greenhouse API."""

import httpx
import pytest

from role_radar import ingest, storage
from role_radar.sources import greenhouse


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
