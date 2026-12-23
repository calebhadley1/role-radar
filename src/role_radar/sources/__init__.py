"""Job sources. Each one is a `fetch(board, client) -> FetchResult` function."""

from role_radar.sources import greenhouse

SOURCES = {"greenhouse": greenhouse.fetch}
