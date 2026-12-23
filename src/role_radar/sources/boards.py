"""Fetching a job board: what every source with one request per board has in common."""

import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

import httpx

from role_radar.failures import ItemFailed
from role_radar.models.jobs import FetchResult, Job

ATTEMPTS = 3


def posting_date(text: str | None) -> str | None:
    """The date in ISO format with its time zone, or None if it is missing or unreadable."""
    try:
        date = datetime.fromisoformat(text or "")
    except ValueError:
        return None
    return date.isoformat() if date.tzinfo else None


def _get(client: httpx.Client, url: str, params: dict[str, str]) -> httpx.Response:
    """GET with a short backoff on rate limiting, server errors and network errors."""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            response = client.get(url, params=params)
            response.raise_for_status()
            return response
        except httpx.HTTPError as error:
            status = getattr(getattr(error, "response", None), "status_code", None)
            retryable = status is None or status == 429 or status >= 500
            if not retryable or attempt == ATTEMPTS:
                raise
            time.sleep(2**attempt)
    raise AssertionError("unreachable")


def fetch_jobs(
    client: httpx.Client,
    url: str,
    params: dict[str, str],
    parse: Callable[[dict[str, Any]], Job],
    is_listed: Callable[[dict[str, Any]], bool] = lambda raw: True,
) -> FetchResult:
    """Fetch a board that answers `{"jobs": [...]}`. Raises ItemFailed if it cannot be read.

    A posting that `parse` cannot handle is reported and skipped, but still counts as listed.
    One that is not `is_listed` is left out, as if the board had not returned it.
    """
    try:
        return _collect(_get(client, url, params).json()["jobs"], parse, is_listed)
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        raise ItemFailed(str(error)) from error


def _collect(
    postings: Any,
    parse: Callable[[dict[str, Any]], Job],
    is_listed: Callable[[dict[str, Any]], bool],
) -> FetchResult:
    if not isinstance(postings, list):
        raise ValueError("unexpected response: 'jobs' is not a list")
    jobs: list[Job] = []
    listed_ids: set[str] = set()
    errors: list[str] = []
    ids_complete = True
    for position, raw in enumerate(postings):
        if not isinstance(raw, dict) or raw.get("id") is None:
            errors.append(f"entry {position}: no job ID")
            ids_complete = False
            continue
        if not is_listed(raw):
            continue
        external_id = str(raw["id"])
        listed_ids.add(external_id)
        try:
            job = parse(raw)
            _check(job)
        except (KeyError, TypeError, AttributeError, ValueError, AssertionError) as error:
            # html.parser raises AssertionError on some malformed markup.
            errors.append(f"job {external_id}: {type(error).__name__}: {error}")
        else:
            jobs.append(job)
    return FetchResult(jobs=jobs, listed_ids=listed_ids, errors=errors, ids_complete=ids_complete)


def _check(job: Job) -> None:
    if not job.title or not job.description:
        raise ValueError("empty title or description")
    # Raises on text SQLite cannot store, such as a lone surrogate.
    job.model_dump_json(exclude={"raw"}).encode()
