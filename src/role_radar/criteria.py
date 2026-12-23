"""The owner's criteria, and the checks made in code rather than by Claude."""

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

from role_radar.config import load_config
from role_radar.models import StoredJob


def _not_placeholder(text: str) -> str:
    if text.strip().startswith("<") and text.strip().endswith(">"):
        raise ValueError(f"replace or delete the template placeholder {text!r}")
    return text


_Text = Annotated[str, Field(min_length=1), AfterValidator(_not_placeholder)]


class Location(BaseModel):
    model_config = ConfigDict(extra="forbid")

    remote: bool | None = None
    cities: list[_Text] = []


class Criteria(BaseModel):
    model_config = ConfigDict(extra="forbid")

    titles: list[_Text] = Field(min_length=1)
    must_have: list[_Text] = []
    nice_to_have: list[_Text] = []
    exclude: list[_Text] = []
    location: Location | None = None
    minimum_salary: int | None = None
    # Checked in code when judging and announcing, and never sent to Claude.
    max_posting_age_days: int | None = Field(default=None, ge=1)

    @field_validator("titles")
    @classmethod
    def titles_contain_words(cls, titles: list[str]) -> list[str]:
        # A title without words would match every job.
        if not all(_words(title) for title in titles):
            raise ValueError("every title needs at least one word")
        return titles


def load_criteria(path: Path) -> Criteria:
    return load_config(path, Criteria)


def _words(text: str) -> set[str]:
    # A leading dot is part of a word, as in ".NET" and "ASP.NET", but not in "Sr.Engineer".
    return set(re.findall(r"(?:(?<![\w.])\.|\.(?=net\b))?\w+[+#]*", text.casefold()))


def title_matches(title: str, wanted: list[str]) -> bool:
    """True if the title has every word of at least one wanted title, in any order."""
    words = _words(title)
    return any(_words(entry) <= words for entry in wanted)


def recent[J: StoredJob](jobs: list[J], max_age_days: int | None) -> list[J]:
    """Jobs posted within the limit. One without a posting date is aged from when first seen."""
    if max_age_days is None:
        return jobs
    oldest = datetime.now(UTC) - timedelta(days=max_age_days)
    return [
        job for job in jobs if datetime.fromisoformat(job.posted_at or job.first_seen_at) >= oldest
    ]
