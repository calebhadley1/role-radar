"""Ashby Job Postings API: https://developers.ashbyhq.com/docs/public-job-posting-api

Reading jobs needs no authentication. One request returns all of a company's published jobs.
"""

import re
from typing import Any
from urllib.parse import quote

import httpx

from role_radar.failures import ItemFailed
from role_radar.models.jobs import FetchResult, Job
from role_radar.sources.boards import fetch_jobs, posting_date
from role_radar.sources.html import html_to_text

API = "https://api.ashbyhq.com/posting-api/job-board/{board}"
# Starts with a letter or digit, so it cannot be a path such as "..".
BOARD_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._-]*")
WORKPLACE_NAMES = {"OnSite": "On-site"}


def _location(raw: dict[str, Any]) -> str | None:
    """Every location and the workplace type, such as "Boston; New York (Hybrid)"."""
    places = [raw.get("location")]
    places += [place.get("location") for place in raw.get("secondaryLocations") or []]
    text = "; ".join(dict.fromkeys(place for place in places if place))
    # Not isRemote, which is also true for hybrid jobs.
    workplace = raw.get("workplaceType")
    if not workplace:
        return text or None
    workplace = WORKPLACE_NAMES.get(workplace, workplace)
    return f"{text} ({workplace})" if text else workplace


def _pay(raw: dict[str, Any]) -> list[str]:
    """One line for each pay range. A job can have several, such as one for each location."""
    tiers = (raw.get("compensation") or {}).get("compensationTiers") or []
    return [
        "Compensation: " + ": ".join(filter(None, (tier.get("title"), tier["tierSummary"])))
        for tier in tiers
        if tier.get("tierSummary")
    ]


def parse_job(board: str, raw: dict[str, Any]) -> Job:
    description = html_to_text(raw["descriptionHtml"])
    if description:
        # Many postings state their pay only in these fields.
        description = "\n".join([description, *_pay(raw)])
    return Job(
        source="ashby",
        board=board,
        external_id=str(raw["id"]),
        title=raw["title"].strip(),
        # The response does not name the company.
        company=board,
        location=_location(raw),
        url=raw["jobUrl"],
        description=description,
        posted_at=posting_date(raw.get("publishedAt")),
        raw=raw,
    )


def _is_listed(raw: dict[str, Any]) -> bool:
    return raw.get("isListed") is not False


class AshbySource:
    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def fetch(self, board: str) -> FetchResult:
        if not BOARD_NAME.fullmatch(board):
            raise ItemFailed(f"invalid Ashby board name: {board!r}")
        return fetch_jobs(
            self._client,
            API.format(board=quote(board)),
            {"includeCompensation": "true"},
            lambda raw: parse_job(board, raw),
            _is_listed,
        )
