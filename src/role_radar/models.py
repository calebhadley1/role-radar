"""The common shape every job source converts its postings into."""

import hashlib
import json
from typing import Any

from pydantic import BaseModel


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
    parsed, so a parsing problem is never mistaken for a closed job.
    """

    jobs: list[Job]
    listed_ids: set[str]
    errors: list[str]
