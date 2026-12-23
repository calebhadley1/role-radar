"""Greenhouse Job Board API: https://docs.greenhouse.io/job-board.html

Reading jobs needs no authentication. One request returns all of a company's open jobs.
"""

import html
import re
import time
from collections.abc import Set
from datetime import datetime
from html.parser import HTMLParser
from typing import Any

import httpx

from role_radar.failures import ItemFailed
from role_radar.models.jobs import FetchResult, Job

API = "https://boards-api.greenhouse.io/v1/boards/{board}/jobs"
BOARD_NAME = re.compile(r"[A-Za-z0-9_-]+")
ATTEMPTS = 3
HIDDEN_TAGS = {"script", "style"}
# Whole property names only, so "backface-visibility: hidden" does not count.
HIDDEN_STYLE = re.compile(
    r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)", re.IGNORECASE
)
# Elements that never have an end tag, so they are never left open.
VOID_TAGS = {"area", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "wbr"}
# A start tag also ends an open element whose end tag was left out: the tags it ends, and the
# containers it does not reach past.
IMPLIED_END = {
    "li": ({"li"}, {"ul", "ol"}),
    "dt": ({"dt", "dd"}, {"dl"}),
    "dd": ({"dt", "dd"}, {"dl"}),
    "tr": ({"tr"}, {"table"}),
    "td": ({"td", "th"}, {"tr", "table"}),
    "th": ({"td", "th"}, {"tr", "table"}),
}
# Start tags that end an open paragraph, as browsers do.
ENDS_PARAGRAPH = set(
    "address article aside blockquote center dd details dialog dir div dl dt fieldset figcaption "
    "figure footer form h1 h2 h3 h4 h5 h6 header hgroup hr li listing main menu nav ol p pre "
    "search section summary table ul xmp".split()
)
# Elements that start and end a line of the extracted text.
BLOCK_TAGS = ENDS_PARAGRAPH | {"br", "tr"}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        # Open elements, outermost first, each with whether it hides its content.
        self.open: list[tuple[str, bool]] = []

    def _close(self, tags: Set[str], stop: Set[str] = frozenset()) -> None:
        """Close the innermost open element in `tags`, along with everything inside it."""
        for index in range(len(self.open) - 1, -1, -1):
            tag = self.open[index][0]
            if tag in tags:
                del self.open[index:]
                return
            if tag in stop:
                return

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in ENDS_PARAGRAPH:
            self._close({"p"})
        if tag in IMPLIED_END:
            self._close(*IMPLIED_END[tag])
        if tag not in VOID_TAGS:
            values = dict(attrs)
            hides = (
                tag in HIDDEN_TAGS
                or "hidden" in values
                or bool(HIDDEN_STYLE.search(values.get("style") or ""))
            )
            self.open.append((tag, hides))
        if tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        self._close({tag})
        if tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not any(hides for _, hides in self.open):
            self.parts.append(data)


def html_to_text(content: str) -> str:
    """Greenhouse returns HTML that is itself entity-escaped, so unescape first."""
    parser = _TextExtractor()
    parser.feed(html.unescape(content))
    parser.close()
    lines = (" ".join(line.split()) for line in "".join(parser.parts).splitlines())
    return "\n".join(line for line in lines if line)


def _posting_date(text: str | None) -> str | None:
    """The date in ISO format with its time zone, or None if it is missing or unreadable."""
    try:
        date = datetime.fromisoformat(text or "")
    except ValueError:
        return None
    return date.isoformat() if date.tzinfo else None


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
        posted_at=_posting_date(raw.get("first_published")),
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


class GreenhouseSource:
    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def fetch(self, board: str) -> FetchResult:
        try:
            return self._fetch(board)
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            raise ItemFailed(str(error)) from error

    def _fetch(self, board: str) -> FetchResult:
        if not BOARD_NAME.fullmatch(board):
            raise ValueError(f"invalid Greenhouse board name: {board!r}")
        payload = _get(self._client, API.format(board=board)).json()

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
        return FetchResult(
            jobs=jobs, listed_ids=listed_ids, errors=errors, ids_complete=ids_complete
        )
