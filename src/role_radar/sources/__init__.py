"""Job sources. Each one is a class that takes an HTTP client and can fetch a board."""

from collections.abc import Callable
from typing import Protocol

import httpx

from role_radar.models.jobs import FetchResult
from role_radar.sources.ashby import AshbySource
from role_radar.sources.greenhouse import GreenhouseSource


class JobSource(Protocol):
    def fetch(self, board: str) -> FetchResult:
        """Return the board's open postings. Raises ItemFailed if they cannot be read."""
        ...


SOURCES: dict[str, Callable[[httpx.Client], JobSource]] = {
    "ashby": AshbySource,
    "greenhouse": GreenhouseSource,
}
