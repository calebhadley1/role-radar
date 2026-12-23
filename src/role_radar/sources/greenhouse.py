"""Greenhouse Job Board API: https://docs.greenhouse.io/job-board.html

Reading jobs needs no authentication. One request returns all of a company's open jobs.
"""

import html
import re
from typing import Any

import httpx

from role_radar.failures import ItemFailed
from role_radar.models.jobs import FetchResult, Job
from role_radar.sources.boards import fetch_jobs, posting_date
from role_radar.sources.html import html_to_text

API = "https://boards-api.greenhouse.io/v1/boards/{board}/jobs"
BOARD_NAME = re.compile(r"[A-Za-z0-9_-]+")


def parse_job(board: str, raw: dict[str, Any]) -> Job:
    return Job(
        source="greenhouse",
        board=board,
        external_id=str(raw["id"]),
        title=raw["title"].strip(),
        company=raw.get("company_name") or board,
        location=(raw.get("location") or {}).get("name"),
        url=raw["absolute_url"],
        # Greenhouse returns HTML that is itself entity-escaped.
        description=html_to_text(html.unescape(raw["content"])),
        posted_at=posting_date(raw.get("first_published")),
        raw=raw,
    )


class GreenhouseSource:
    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def fetch(self, board: str) -> FetchResult:
        if not BOARD_NAME.fullmatch(board):
            raise ItemFailed(f"invalid Greenhouse board name: {board!r}")
        url = API.format(board=board)
        return fetch_jobs(self._client, url, {"content": "true"}, lambda raw: parse_job(board, raw))
