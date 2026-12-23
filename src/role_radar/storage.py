"""SQLite storage.

`jobs` holds the current state of each posting. `postings` keeps every distinct version of
the raw payload (ignoring timestamp-only updates), so new evaluation logic can be re-run over
old data.
"""

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from role_radar.models import FetchResult, hash_raw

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
"""


@dataclass
class Counts:
    new: int = 0
    changed: int = 0
    unchanged: int = 0
    closed: int = 0


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.executescript(SCHEMA)
    _add_raw_hash(connection)
    return connection


def _add_raw_hash(connection: sqlite3.Connection) -> None:
    """Upgrade databases created before `postings` was keyed on the raw payload."""
    columns = {row[1] for row in connection.execute("PRAGMA table_info(postings)")}
    if "raw_hash" in columns:
        return
    connection.create_function("raw_hash", 1, lambda text: hash_raw(json.loads(text)))
    connection.executescript(
        "BEGIN;"
        "ALTER TABLE postings RENAME TO postings_old;" + SCHEMA + "INSERT OR IGNORE INTO postings "
        "SELECT source, board, external_id, content_hash, fetched_at, raw_json, "
        "raw_hash(raw_json) FROM postings_old;"
        "DROP TABLE postings_old;"
        "COMMIT;"
    )


def save(
    connection: sqlite3.Connection,
    source: str,
    board: str,
    result: FetchResult,
    now: datetime | None = None,
) -> Counts:
    """Store one board's fetch in a single transaction.

    Open jobs that the board no longer lists are marked closed, unless some listed IDs could
    not be read.
    """
    timestamp = (now or datetime.now(UTC)).isoformat()
    counts = Counts()
    with connection:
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
                "INSERT OR IGNORE INTO postings VALUES (?, ?, ?, ?, ?, ?, ?)",
                (*key, content_hash, timestamp, json.dumps(job.raw), hash_raw(job.raw)),
            )
        for external_id, (_, closed_at) in known.items():
            if result.ids_complete and closed_at is None and external_id not in result.listed_ids:
                connection.execute(
                    "UPDATE jobs SET closed_at = ? "
                    "WHERE source = ? AND board = ? AND external_id = ?",
                    (timestamp, source, board, external_id),
                )
                counts.closed += 1
    return counts
