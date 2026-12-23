"""Announce matches that have not been announced yet."""

import time

from role_radar.criteria import recent
from role_radar.discord import DiscordChannel
from role_radar.failures import FailureGuard
from role_radar.storage import Store

PAUSE_SECONDS = 1.0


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

    def run(self) -> int:
        """Announce open matches within the age limit, best first, one message each.

        A match is recorded once it has been sent, so a failed one is sent on the next run.
        Returns the number that failed.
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
        print(
            f"{sent} sent, {guard.failures} failed, "
            f"{len(matches) - sent - guard.failures} not tried, "
            f"{len(unsent) - len(matches)} skipped as too old"
        )
        return guard.failures
