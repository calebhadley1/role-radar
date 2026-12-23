"""Greenhouse Job Board API: https://docs.greenhouse.io/job-board.html

Reading jobs needs no authentication. One request returns all of a company's open jobs.
"""

import html
import re
import time
from html.parser import HTMLParser
from typing import Any

import httpx

from role_radar.models import FetchResult, Job

API = "https://boards-api.greenhouse.io/v1/boards/{board}/jobs"
BOARD_NAME = re.compile(r"[A-Za-z0-9_-]+")
ATTEMPTS = 3
BLOCK_TAGS = {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr"}
HIDDEN_TAGS = {"script", "style"}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden = False

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in HIDDEN_TAGS:
            self.hidden = True
        if tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in HIDDEN_TAGS:
            self.hidden = False
        if tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


def html_to_text(content: str) -> str:
    """Greenhouse returns HTML that is itself entity-escaped, so unescape first."""
    parser = _TextExtractor()
    parser.feed(html.unescape(content))
    parser.close()
    lines = (" ".join(line.split()) for line in "".join(parser.parts).splitlines())
    return "\n".join(line for line in lines if line)


def parse_job(board: str, raw: dict[str, Any]) -> Job:
    job = Job(
        source="greenhouse",
        board=board,
        external_id=str(raw["id"]),
        title=raw["title"].strip(),
        company=raw.get("company_name") or board,
        location=(raw.get("location") or {}).get("name"),
        url=raw["absolute_url"],
        description=html_to_text(raw["content"]),
        posted_at=raw.get("first_published"),
        raw=raw,
    )
    if not job.title or not job.description:
        raise ValueError("empty title or description")
    # Raises on text SQLite cannot store, such as a lone surrogate.
    job.model_dump_json(exclude={"raw"}).encode()
    return job


def _get(client: httpx.Client, url: str) -> httpx.Response:
    """GET with a short backoff on rate limiting, server errors and network errors."""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            response = client.get(url, params={"content": "true"})
            response.raise_for_status()
            return response
        except httpx.HTTPError as error:
            status = getattr(getattr(error, "response", None), "status_code", None)
            retryable = status is None or status == 429 or status >= 500
            if not retryable or attempt == ATTEMPTS:
                raise
            time.sleep(2**attempt)
    raise AssertionError("unreachable")


def fetch(board: str, client: httpx.Client) -> FetchResult:
    if not BOARD_NAME.fullmatch(board):
        raise ValueError(f"invalid Greenhouse board name: {board!r}")
    payload = _get(client, API.format(board=board)).json()

    jobs: list[Job] = []
    listed_ids: set[str] = set()
    errors: list[str] = []
    ids_complete = True
    if not isinstance(payload["jobs"], list):
        raise ValueError("unexpected response: 'jobs' is not a list")
    for position, raw in enumerate(payload["jobs"]):
        if not isinstance(raw, dict) or raw.get("id") is None:
            errors.append(f"entry {position}: no job ID")
            ids_complete = False
            continue
        external_id = str(raw["id"])
        listed_ids.add(external_id)
        try:
            jobs.append(parse_job(board, raw))
        except (KeyError, TypeError, AttributeError, ValueError, AssertionError) as error:
            # html.parser raises AssertionError on some malformed markup.
            errors.append(f"job {external_id}: {type(error).__name__}: {error}")
    return FetchResult(jobs=jobs, listed_ids=listed_ids, errors=errors, ids_complete=ids_complete)
