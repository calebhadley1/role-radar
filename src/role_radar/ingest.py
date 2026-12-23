"""Fetch every configured board and store the results."""

import logging
import time
from collections.abc import Mapping
from dataclasses import dataclass

from role_radar.failures import ItemFailed
from role_radar.models.companies import Companies
from role_radar.sources import JobSource
from role_radar.storage import StorageError, Store
from role_radar.text import printable

logger = logging.getLogger(__name__)

PAUSE_SECONDS = 1.0


@dataclass(frozen=True)
class IngestSummary:
    """How many boards were tried, and how many had any failure."""

    boards: int
    failed: int


class Ingestor:
    def __init__(
        self, store: Store, sources: Mapping[str, JobSource], pause: float = PAUSE_SECONDS
    ) -> None:
        self._store = store
        self._sources = sources
        self._pause = pause

    def run(self, companies: Companies) -> IngestSummary:
        """Ingest each board and log what changed.

        A board that cannot be fetched, parsed or stored is left as it was. A board with only
        some unparseable postings is stored, but still counts as a failure.
        """
        boards = companies.boards()
        failed = 0
        for index, (source, board) in enumerate(boards):
            if index:
                time.sleep(self._pause)
            try:
                skipped = self._ingest(source, board)
            except ItemFailed as error:
                logger.error(f"{source}/{board}: FAILED: {printable(str(error))}")
                failed += 1
            else:
                failed += bool(skipped)
        return IngestSummary(boards=len(boards), failed=failed)

    def _ingest(self, source: str, board: str) -> int:
        """Fetch and store one board. Returns the number of postings skipped."""
        result = self._sources[source].fetch(board)
        if result.errors and not result.jobs:
            raise ItemFailed(
                f"none of {len(result.errors)} postings could be parsed, "
                f"first error: {result.errors[0]}"
            )
        try:
            counts = self._store.save_board(source, board, result)
        except (StorageError, ValueError) as error:
            raise ItemFailed(f"could not store: {error}") from error
        logger.info(
            f"{source}/{board}: {counts.new} new, {counts.changed} changed, "
            f"{counts.unchanged} unchanged, {counts.closed} closed, {len(result.errors)} skipped"
        )
        for message in result.errors:
            logger.warning(f"  skipped {printable(message)}")
        return len(result.errors)
