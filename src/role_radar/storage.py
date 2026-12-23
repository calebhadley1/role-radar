"""SQLite storage.

`jobs` holds the current state of each posting. `postings` keeps every distinct version of
the raw payload (ignoring timestamp-only updates), so new evaluation logic can be re-run over
old data. Its `fetched_at` is when that version was last seen. `evaluations` holds the latest
verdict on each job, with the posting version it was made from. `notifications` records the
matches already announced, so each job is announced once.
"""

import json
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, fields
from datetime import UTC, datetime
from pathlib import Path
from typing import Self

from role_radar.models.jobs import FetchResult, Match, StoredJob, hash_raw

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    source TEXT NOT NULL,
    board TEXT NOT NULL,
    external_id TEXT NOT NULL,
    title TEXT NOT NULL,
    company TEXT NOT NULL,
    location TEXT,
    url TEXT NOT NULL,
    description TEXT NOT NULL,
    posted_at TEXT,
    content_hash TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    changed_at TEXT NOT NULL,
    closed_at TEXT,
    PRIMARY KEY (source, board, external_id)
);
CREATE TABLE IF NOT EXISTS postings (
    source TEXT NOT NULL,
    board TEXT NOT NULL,
    external_id TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    raw_json TEXT NOT NULL,
    raw_hash TEXT NOT NULL,
    PRIMARY KEY (source, board, external_id, raw_hash)
);
CREATE TABLE IF NOT EXISTS evaluations (
    source TEXT NOT NULL,
    board TEXT NOT NULL,
    external_id TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    model TEXT NOT NULL,
    matched INTEGER NOT NULL,
    score INTEGER NOT NULL,
    reason TEXT NOT NULL,
    evaluated_at TEXT NOT NULL,
    PRIMARY KEY (source, board, external_id)
);
CREATE TABLE IF NOT EXISTS notifications (
    source TEXT NOT NULL,
    board TEXT NOT NULL,
    external_id TEXT NOT NULL,
    notified_at TEXT NOT NULL,
    PRIMARY KEY (source, board, external_id)
);
"""

# In field order, so a row can be passed straight to StoredJob.
JOB_COLUMNS = ", ".join(f"jobs.{field.name}" for field in fields(StoredJob))


class StorageError(Exception):
    """A change could not be written. Nothing from it was kept."""


@dataclass
class Counts:
    new: int = 0
    changed: int = 0
    unchanged: int = 0
    closed: int = 0


class Store:
    """The job database. Creates the file and any missing tables when opened."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(path)
        self._connection.executescript(SCHEMA)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        self._connection.close()

    @contextmanager
    def _transaction(self) -> Generator[sqlite3.Connection]:
        """Commit on success, and undo everything on an error."""
        try:
            with self._connection:
                yield self._connection
        except sqlite3.Error as error:
            raise StorageError(str(error)) from error

    def save_board(
        self,
        source: str,
        board: str,
        result: FetchResult,
    ) -> Counts:
        """Store one board's fetch in a single transaction.

        Open jobs that the board no longer lists are marked closed, unless some listed IDs could
        not be read.
        """
        timestamp = datetime.now(UTC).isoformat()
        counts = Counts()
        with self._transaction() as connection:
            known = {
                external_id: (content_hash, closed_at)
                for external_id, content_hash, closed_at in connection.execute(
                    "SELECT external_id, content_hash, closed_at FROM jobs "
                    "WHERE source = ? AND board = ?",
                    (source, board),
                )
            }
            for job in result.jobs:
                key = (source, board, job.external_id)
                content_hash = job.content_hash
                previous = known.get(job.external_id)
                if previous is None:
                    counts.new += 1
                elif previous[0] != content_hash:
                    counts.changed += 1
                else:
                    counts.unchanged += 1
                known[job.external_id] = (content_hash, None)
                connection.execute(
                    """
                    INSERT INTO jobs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                    ON CONFLICT (source, board, external_id) DO UPDATE SET
                        title = excluded.title,
                        company = excluded.company,
                        location = excluded.location,
                        url = excluded.url,
                        description = excluded.description,
                        posted_at = excluded.posted_at,
                        last_seen_at = excluded.last_seen_at,
                        changed_at = CASE WHEN jobs.content_hash = excluded.content_hash
                            THEN jobs.changed_at ELSE excluded.changed_at END,
                        content_hash = excluded.content_hash,
                        closed_at = NULL
                    """,
                    (
                        *key,
                        job.title,
                        job.company,
                        job.location,
                        job.url,
                        job.description,
                        job.posted_at,
                        content_hash,
                        timestamp,
                        timestamp,
                        timestamp,
                    ),
                )
                connection.execute(
                    "INSERT INTO postings VALUES (?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT (source, board, external_id, raw_hash) "
                    "DO UPDATE SET fetched_at = excluded.fetched_at",
                    (*key, content_hash, timestamp, json.dumps(job.raw), hash_raw(job.raw)),
                )
            for external_id, (_, closed_at) in known.items():
                if (
                    result.ids_complete
                    and closed_at is None
                    and external_id not in result.listed_ids
                ):
                    connection.execute(
                        "UPDATE jobs SET closed_at = ? "
                        "WHERE source = ? AND board = ? AND external_id = ?",
                        (timestamp, source, board, external_id),
                    )
                    counts.closed += 1
        return counts

    def unevaluated_jobs(self) -> list[StoredJob]:
        """Open jobs with no verdict for their current content, newest first."""
        rows = self._connection.execute(
            f"""
            SELECT {JOB_COLUMNS} FROM jobs
            LEFT JOIN evaluations AS e
                ON e.source = jobs.source AND e.board = jobs.board
                AND e.external_id = jobs.external_id
                AND e.content_hash = jobs.content_hash
            WHERE jobs.closed_at IS NULL AND e.external_id IS NULL
            ORDER BY jobs.first_seen_at DESC, jobs.source, jobs.board, jobs.external_id
            """
        )
        return [StoredJob(*row) for row in rows]

    def save_evaluation(
        self,
        job: StoredJob,
        model: str,
        matched: bool,
        score: int,
        reason: str,
    ) -> None:
        """Replace the verdict on one job."""
        with self._transaction() as connection:
            connection.execute(
                "INSERT OR REPLACE INTO evaluations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    job.source,
                    job.board,
                    job.external_id,
                    job.content_hash,
                    model,
                    matched,
                    score,
                    reason,
                    datetime.now(UTC).isoformat(),
                ),
            )

    def unnotified_matches(self) -> list[Match]:
        """Open jobs whose current content matched and that were never announced, best first."""
        rows = self._connection.execute(
            f"""
            SELECT {JOB_COLUMNS}, e.score, e.reason FROM jobs
            JOIN evaluations AS e USING (source, board, external_id, content_hash)
            LEFT JOIN notifications AS n USING (source, board, external_id)
            WHERE jobs.closed_at IS NULL AND e.matched AND n.external_id IS NULL
            ORDER BY
                e.score DESC, jobs.first_seen_at DESC, jobs.source, jobs.board, jobs.external_id
            """
        )
        return [Match(*row) for row in rows]

    def record_notification(self, job: StoredJob) -> None:
        with self._transaction() as connection:
            connection.execute(
                "INSERT INTO notifications VALUES (?, ?, ?, ?)",
                (job.source, job.board, job.external_id, datetime.now(UTC).isoformat()),
            )
