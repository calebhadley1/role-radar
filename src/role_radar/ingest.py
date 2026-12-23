"""Fetch every configured board and store the results."""

import sqlite3
import time
from pathlib import Path
from typing import Annotated

import httpx
from pydantic import BaseModel, ConfigDict, StringConstraints

from role_radar import storage
from role_radar.config import load_config
from role_radar.sources import SOURCES
from role_radar.text import printable

PAUSE_SECONDS = 1.0


BoardName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Companies(BaseModel):
    """The boards to follow, with one field for each entry in SOURCES."""

    model_config = ConfigDict(extra="forbid")

    greenhouse: list[BoardName] = []


def load_companies(path: Path) -> list[tuple[str, str]]:
    """Read the companies file into (source, board) pairs."""
    companies = load_config(path, Companies)
    return [(source, board) for source, boards in companies for board in boards]


def run(
    connection: sqlite3.Connection,
    companies: list[tuple[str, str]],
    client: httpx.Client,
    pause: float = PAUSE_SECONDS,
) -> int:
    """Ingest each board, printing a summary. Returns the number of boards with failures.

    A board that cannot be fetched, parsed or stored is left as it was. A board with only some
    unparseable postings is stored, but still counts as a failure.
    """
    failures = 0
    for index, (source, board) in enumerate(companies):
        if index:
            time.sleep(pause)
        try:
            result = SOURCES[source](board, client)
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            print(f"{source}/{board}: FAILED: {error}")
            failures += 1
            continue
        if result.errors and not result.jobs:
            print(
                f"{source}/{board}: FAILED: none of {len(result.errors)} postings could be "
                f"parsed, first error: {printable(result.errors[0])}"
            )
            failures += 1
            continue
        try:
            counts = storage.save(connection, source, board, result)
        except (sqlite3.Error, ValueError) as error:
            print(f"{source}/{board}: FAILED: could not store: {error}")
            failures += 1
            continue
        print(
            f"{source}/{board}: {counts.new} new, {counts.changed} changed, "
            f"{counts.unchanged} unchanged, {counts.closed} closed, {len(result.errors)} skipped"
        )
        for message in result.errors:
            print(f"  skipped {printable(message)}")
        if result.errors:
            failures += 1
    return failures
