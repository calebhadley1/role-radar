"""Post matches that have not been announced yet to a Discord webhook."""

import re
import sqlite3
import time

import httpx

from role_radar import storage
from role_radar.evaluate import recent
from role_radar.text import printable

PAUSE_SECONDS = 1.0
MAX_ATTEMPTS = 3
MAX_WAIT_SECONDS = 60.0
# Stops an outage from failing every match one by one.
MAX_CONSECUTIVE_FAILURES = 5
MAX_URL_LENGTH = 1000
# The webhook is wrong or rate limited, so no other message would get through either.
WEBHOOK_FAILURES = {401, 404, 429}
# Failures to connect, so the message cannot have been delivered.
CONNECT_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout)
# Discord's flag for not expanding links into previews.
SUPPRESS_EMBEDS = 4


def _plain(text: str, limit: int) -> str:
    """Make text from outside inert in Discord, at most `limit` characters long."""
    # A zero-width space stops a bare link from being clickable.
    text = printable(text).replace("://", ":\u200b//")
    text = re.sub(r"([\\`*_~|>#\-\[\]()<])", r"\\\1", text)
    if len(text) > limit:
        # Cut between characters, never between a backslash and what it escapes.
        kept = re.match(r"(?:\\.|[^\\])*", text[: limit - 1]).group()
        text = kept + "…"
    return text


def _link(url: str) -> str | None:
    """The job's URL made safe to post, or None if it cannot be."""
    if not (url.isprintable() and re.fullmatch(r"https?://\S+", url)):
        return None
    # Brackets would let a URL spell out a link that hides where it goes.
    url = re.sub(r"[\[\]()]", lambda found: f"%{ord(found.group()):02X}", url)
    # A shortened URL would lead somewhere else, so a long one is left out.
    return url if len(url) <= MAX_URL_LENGTH else None


def format_match(match: sqlite3.Row) -> str:
    """One match as a message. The limits keep it under Discord's 2000 characters."""
    lines = [f"**{match['score']}** · {_plain(match['title'], 200)}"]
    place = f" · {_plain(match['location'], 100)}" if match["location"] else ""
    lines.append(_plain(match["company"], 100) + place)
    lines.append(_plain(match["reason"], 500))
    lines.append(_link(match["url"]) or "(link left out: not a usable URL)")
    return "\n".join(lines)


def _wait_seconds(response: httpx.Response) -> float:
    try:
        seconds = float(response.headers["Retry-After"])
    except (KeyError, ValueError):
        return PAUSE_SECONDS
    return min(max(seconds, 0.0), MAX_WAIT_SECONDS)


def _post(client: httpx.Client, webhook_url: str, content: str) -> None:
    """Send one message, retrying on rate limits, server errors and failures to connect."""
    # Without wait=true, Discord can accept a message, fail to save it and report no error.
    url = httpx.URL(webhook_url).copy_merge_params({"wait": "true"})
    # Without allowed_mentions, an "@everyone" in a posting would ping the whole server.
    body = {"content": content, "allowed_mentions": {"parse": []}, "flags": SUPPRESS_EMBEDS}
    for attempt in range(1, MAX_ATTEMPTS + 1):
        wait = 2.0**attempt
        try:
            response = client.post(url, json=body)
        except CONNECT_ERRORS:
            if attempt == MAX_ATTEMPTS:
                raise
        else:
            status = response.status_code
            if attempt == MAX_ATTEMPTS or (status != 429 and status < 500):
                response.raise_for_status()
                return
            if status == 429:
                wait = _wait_seconds(response)
        time.sleep(wait)


def run(
    connection: sqlite3.Connection,
    webhook_url: str,
    client: httpx.Client,
    max_posting_age_days: int | None = None,
    pause: float = PAUSE_SECONDS,
) -> int:
    """Announce open matches within the age limit, best first, one message each.

    A match is recorded once Discord accepts it, so a failed one is sent on the next run.
    A failure that may be about one message does not stop the rest, unless several come in a row.
    Returns the number that failed.
    Errors are reported without their text, which would include the secret webhook URL.
    """
    unsent = storage.unnotified_matches(connection)
    matches = recent(unsent, max_posting_age_days)
    sent = failures = in_a_row = 0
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
            if status in WEBHOOK_FAILURES:
                break
            # A 400 is about this message, so Discord itself is working.
            in_a_row = 0 if status == 400 else in_a_row + 1
        except (*CONNECT_ERRORS, httpx.InvalidURL) as error:
            print(f"{name}: FAILED: could not reach Discord ({type(error).__name__})")
            failures += 1
            break
        except httpx.HTTPError as error:
            print(f"{name}: FAILED: no answer from Discord ({type(error).__name__})")
            failures += 1
            in_a_row += 1
        else:
            storage.record_notification(connection, match)
            sent += 1
            in_a_row = 0
        if in_a_row == MAX_CONSECUTIVE_FAILURES:
            print(f"STOPPED: {in_a_row} failures in a row")
            break
    print(
        f"{sent} sent, {failures} failed, {len(matches) - sent - failures} not tried, "
        f"{len(unsent) - len(matches)} skipped as too old"
    )
    return failures
