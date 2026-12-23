"""How the stages fail: what an adapter can report, and when a stage gives up.

An adapter turns its vendor's errors into one of the three exceptions here, so the stages need
not know which vendor they use. Their text is logged, so it must not hold secrets.
"""

import logging
from collections.abc import Generator
from contextlib import contextmanager

from role_radar.text import printable

logger = logging.getLogger(__name__)

# Stops an outage or an empty credit balance from failing every job one by one.
MAX_CONSECUTIVE_FAILURES = 5


class ItemFailed(Exception):
    """Only this item failed. The service itself is working."""


class ServiceFailed(Exception):
    """The service failed in a way that may or may not affect other items."""


class ServiceUnusable(Exception):
    """No other item would get through either."""


class FailureGuard:
    """Reports and counts failed attempts, and says when to stop trying.

    `stopped` becomes true when the service is unusable, or fails several times in a row.
    """

    def __init__(self) -> None:
        self.failures = 0
        self.stopped = False
        self._in_a_row = 0

    @contextmanager
    def attempt(self, label: str) -> Generator[None]:
        try:
            yield
        except ItemFailed as error:
            self._in_a_row = 0
            self._report(label, error)
        except ServiceFailed as error:
            self._in_a_row += 1
            self._report(label, error)
            if self._in_a_row == MAX_CONSECUTIVE_FAILURES:
                self._stop(f"{self._in_a_row} failures in a row")
        except ServiceUnusable as error:
            self._report(label, error)
            self._stop("nothing else would get through")
        else:
            self._in_a_row = 0

    def _report(self, label: str, error: Exception) -> None:
        self.failures += 1
        logger.error(f"{label}: FAILED: {printable(str(error))}")

    def _stop(self, reason: str) -> None:
        self.stopped = True
        logger.error(f"STOPPED: {reason}")
