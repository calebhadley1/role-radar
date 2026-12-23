"""The shapes jobs take: `Job` as a source returns it, `StoredJob` as the store returns it."""

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from pydantic import BaseModel

from role_radar.text import printable

# Raw fields that can move without the posting changing.
VOLATILE_RAW_FIELDS = {"updated_at"}


def hash_raw(raw: dict[str, Any]) -> str:
    """Identifies a distinct raw payload, ignoring volatile fields and key order."""
    stable = {key: value for key, value in raw.items() if key not in VOLATILE_RAW_FIELDS}
    return hashlib.sha256(json.dumps(stable, sort_keys=True).encode()).hexdigest()


class Job(BaseModel):
    source: str
    board: str
    external_id: str
    title: str
    company: str
    location: str | None = None
    url: str
    description: str
    posted_at: str | None = None
    raw: dict[str, Any]

    @property
    def content_hash(self) -> str:
        """Changes only when something worth re-evaluating changes.

        Source timestamps are left out because they can move without the posting changing.
        """
        content = json.dumps([self.title, self.location, self.description])
        return hashlib.sha256(content.encode()).hexdigest()


class FetchResult(BaseModel):
    """One board's postings.

    `listed_ids` holds every posting the board returned, including any that could not be
    parsed, so a parsing problem is never mistaken for a closed job. If a posting's ID could
    not be read, `ids_complete` is False and missing jobs must not be treated as closed.
    """

    jobs: list[Job]
    listed_ids: set[str]
    errors: list[str]
    ids_complete: bool = True


@dataclass(frozen=True)
class StoredJob:
    """The current state of one posting. Times are ISO format with a time zone."""

    source: str
    board: str
    external_id: str
    title: str
    company: str
    location: str | None
    url: str
    description: str
    posted_at: str | None
    content_hash: str
    first_seen_at: str

    @property
    def label(self) -> str:
        """Names the job in printed output."""
        return f"{self.source}/{self.board} job {printable(self.external_id)}"

    @property
    def listed_at(self) -> datetime:
        """When it was posted, or first seen if it has no posting date."""
        return datetime.fromisoformat(self.posted_at or self.first_seen_at)


@dataclass(frozen=True)
class Match(StoredJob):
    """A stored job that fits the criteria, with its verdict."""

    score: int
    reason: str
