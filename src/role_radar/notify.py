"""Post matches that have not been announced yet to a Discord webhook."""

import re
import sqlite3
import time

import httpx

from role_radar import storage
from role_radar.text import printable

PAUSE_SECONDS = 1.0
MAX_ATTEMPTS = 3
MAX_WAIT_SECONDS = 60.0
# Discord's flag for not expanding links into previews.
SUPPRESS_EMBEDS = 4


def _plain(text: str, limit: int) -> str:
    """Flatten and shorten text from outside, and stop Discord reading it as formatting."""
    text = printable(text)
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    return re.sub(r"([\\`*_~|>#\-\[\]()<])", r"\\\1", text)


def format_match(match: sqlite3.Row) -> str:
    """One match as a message. The limits keep it under Discord's 2000 characters."""
    lines = [f"**{match['score']}** · {_plain(match['title'], 200)}"]
    place = f" · {_plain(match['location'], 100)}" if match["location"] else ""
    lines.append(_plain(match["company"], 100) + place)
    lines.append(_plain(match["reason"], 500))
    lines.append(printable(match["url"])[:500])
    return "\n".join(lines)


def _wait_seconds(response: httpx.Response) -> float:
    try:
        seconds = float(response.headers["Retry-After"])
    except (KeyError, ValueError):
        return PAUSE_SECONDS
    return min(max(seconds, 0.0), MAX_WAIT_SECONDS)


def _post(client: httpx.Client, webhook_url: str, content: str) -> None:
    """Send one message, waiting and retrying when Discord says to slow down."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        response = client.post(
            webhook_url,
            # Without this, an "@everyone" in a posting would ping the whole server.
            json={"content": content, "allowed_mentions": {"parse": []}, "flags": SUPPRESS_EMBEDS},
        )
        if response.status_code != 429 or attempt == MAX_ATTEMPTS:
            break
        time.sleep(_wait_seconds(response))
    response.raise_for_status()


def run(
    connection: sqlite3.Connection,
    webhook_url: str,
    client: httpx.Client,
    pause: float = PAUSE_SECONDS,
) -> int:
    """Announce open matches, best first, one message each. Returns the number that failed.

    A match is recorded once Discord accepts it, so a failed one is sent on the next run.
    Errors are reported without their text, which would include the secret webhook URL.
    """
    matches = storage.unnotified_matches(connection)
    sent = failures = 0
    for index, match in enumerate(matches):
        if index:
            time.sleep(pause)
        name = f"{match['source']}/{match['board']} job {printable(match['external_id'])}"
        try:
            _post(client, webhook_url, format_match(match))
        except httpx.HTTPStatusError as error:
            status = error.response.status_code
            print(f"{name}: FAILED: Discord answered {status}")
            failures += 1
            # A 400 is about this message. Anything else would fail the rest too.
            if status == 400:
                continue
            break
        except (httpx.HTTPError, httpx.InvalidURL) as error:
            print(f"{name}: FAILED: could not reach Discord ({type(error).__name__})")
            failures += 1
            break
        storage.record_notification(connection, match)
        sent += 1
    print(f"{sent} sent, {failures} failed, {len(matches) - sent - failures} not tried")
    return failures
