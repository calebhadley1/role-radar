"""What the owner is looking for."""

import re
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

from role_radar.models.jobs import StoredJob


def _not_placeholder(text: str) -> str:
    if text.strip().startswith("<") and text.strip().endswith(">"):
        raise ValueError(f"replace or delete the template placeholder {text!r}")
    return text


def _words(text: str) -> set[str]:
    # A leading dot is part of a word, as in ".NET" and "ASP.NET", but not in "Sr.Engineer".
    return set(re.findall(r"(?:(?<![\w.])\.|\.(?=net\b))?\w+[+#]*", text.casefold()))


def _stated(values: dict) -> dict:
    """Drop unset values and empty lists, which place no restriction."""
    nested = {k: _stated(v) if isinstance(v, dict) else v for k, v in values.items()}
    return {k: v for k, v in nested.items() if v not in (None, [], {})}


_Text = Annotated[str, Field(min_length=1), AfterValidator(_not_placeholder)]


class Location(BaseModel):
    model_config = ConfigDict(extra="forbid")

    remote: bool | None = None
    cities: list[_Text] = []


class Criteria(BaseModel):
    """What to look for. Everything but the age limit is for a judge to check as well."""

    model_config = ConfigDict(extra="forbid")

    titles: list[_Text] = Field(min_length=1)
    must_have: list[_Text] = []
    nice_to_have: list[_Text] = []
    exclude: list[_Text] = []
    location: Location | None = None
    minimum_salary: int | None = None
    max_posting_age_days: int | None = Field(default=None, ge=1)

    @field_validator("titles")
    @classmethod
    def titles_contain_words(cls, titles: list[str]) -> list[str]:
        # A title without words would match every job.
        if not all(_words(title) for title in titles):
            raise ValueError("every title needs at least one word")
        return titles

    def wants_title(self, title: str) -> bool:
        """True if the title has every word of at least one wanted title, in any order."""
        words = _words(title)
        return any(_words(wanted) <= words for wanted in self.titles)

    def is_recent(self, job: StoredJob) -> bool:
        """True if the job is within the age limit, or there is none."""
        if self.max_posting_age_days is None:
            return True
        return job.listed_at >= datetime.now(UTC) - timedelta(days=self.max_posting_age_days)

    def restrictions(self) -> dict[str, Any]:
        """What a judge has to check, leaving out anything that is not set."""
        return _stated(self.model_dump(exclude={"max_posting_age_days"}))
