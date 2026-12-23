"""Announce matches that have not been announced yet."""

import logging
import time
from dataclasses import dataclass

from role_radar.criteria import recent
from role_radar.discord import DiscordChannel
from role_radar.failures import FailureGuard
from role_radar.storage import Store

logger = logging.getLogger(__name__)

PAUSE_SECONDS = 1.0


@dataclass(frozen=True)
class NotifySummary:
    """What happened to the matches waiting to be announced in one run."""

    sent: int
    failed: int
    not_tried: int
    too_old: int


class Notifier:
    def __init__(
        self,
        store: Store,
        channel: DiscordChannel,
        max_posting_age_days: int | None = None,
        pause: float = PAUSE_SECONDS,
    ) -> None:
        self._store = store
        self._channel = channel
        self._max_posting_age_days = max_posting_age_days
        self._pause = pause

    def run(self) -> NotifySummary:
        """Announce open matches within the age limit, best first, one message each.

        A match is recorded once it has been sent, so a failed one is sent on the next run.
        """
        unsent = self._store.unnotified_matches()
        matches = recent(unsent, self._max_posting_age_days)
        sent = 0
        guard = FailureGuard()
        for index, match in enumerate(matches):
            if index:
                time.sleep(self._pause)
            with guard.attempt(match.label):
                self._channel.send(match)
                self._store.record_notification(match)
                sent += 1
            if guard.stopped:
                break
        summary = NotifySummary(
            sent=sent,
            failed=guard.failures,
            not_tried=len(matches) - sent - guard.failures,
            too_old=len(unsent) - len(matches),
        )
        logger.info(
            f"{summary.sent} sent, {summary.failed} failed, {summary.not_tried} not tried, "
            f"{summary.too_old} skipped as too old"
        )
        return summary
