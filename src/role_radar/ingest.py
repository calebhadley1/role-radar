"""Fetch every configured board and store the results."""

import sqlite3
import time
from pathlib import Path

import httpx
import yaml

from role_radar import storage
from role_radar.sources import SOURCES

PAUSE_SECONDS = 1.0


class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that rejects a repeated key instead of keeping only the last one."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict:
        seen = set()
        for key, _ in node.value:
            if not isinstance(key, yaml.ScalarNode):
                continue
            if key.value in seen:
                raise yaml.constructor.ConstructorError(
                    None, None, f"duplicate key {key.value!r}", key.start_mark
                )
            seen.add(key.value)
        return super().construct_mapping(node, deep)


def load_companies(path: Path) -> list[tuple[str, str]]:
    """Read `{source: [board, ...]}` from YAML into (source, board) pairs."""
    try:
        config = yaml.load(path.read_text(encoding="utf-8"), Loader=_UniqueKeyLoader) or {}
    except yaml.YAMLError as error:
        raise ValueError(f"{path}: invalid YAML: {error}") from error
    if not isinstance(config, dict):
        raise ValueError(f"{path}: expected a mapping of source name to a list of boards")
    pairs: list[tuple[str, str]] = []
    for source, boards in config.items():
        if source not in SOURCES:
            raise ValueError(f"{path}: unknown source {source!r}")
        if not isinstance(boards, list):
            raise ValueError(f"{path}: {source} must be a list of board names")
        if not all(isinstance(board, str) and board.strip() for board in boards):
            raise ValueError(f"{path}: every {source} board name must be non-empty text")
        pairs.extend((source, board) for board in boards)
    return pairs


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
                f"parsed, first error: {result.errors[0]}"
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
            print(f"  skipped {message}")
        if result.errors:
            failures += 1
    return failures
