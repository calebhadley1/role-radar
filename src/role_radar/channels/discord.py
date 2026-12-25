"""Post matches and run status to a Discord webhook."""

import re
import time

import httpx

from role_radar.failures import ItemFailed, ServiceFailed, ServiceUnusable
from role_radar.models.jobs import Match
from role_radar.text import printable

# Used when Discord does not say how long to wait.
DEFAULT_WAIT_SECONDS = 1.0
MAX_ATTEMPTS = 3
MAX_WAIT_SECONDS = 60.0
MAX_URL_LENGTH = 1000
# The webhook is wrong or rate limited, so no other message would get through either.
WEBHOOK_FAILURES = {401, 404, 429}
# Failures to connect, so the message cannot have been delivered.
CONNECT_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout)
# Discord's flag for not expanding links into previews.
SUPPRESS_EMBEDS = 4
# Under Discord's limit of 2000.
MAX_STATUS_LENGTH = 1900


def _plain(text: str, limit: int) -> str:
    """Make text from outside inert in Discord, at most `limit` characters long."""
    # A zero-width space stops a bare link from being clickable.
    text = printable(text).replace("://", ":\u200b//")
    text = re.sub(r"([\\`*_~|>#\-\[\]()<])", r"\\\1", text)
    if len(text) > limit:
        # Cut between characters, never between a backslash and what it escapes.
        text = "".join(re.findall(r"\\.|[^\\]", text[: limit - 1])) + "…"
    return text


def _link(url: str) -> str | None:
    """The job's URL made safe to post, or None if it cannot be."""
    if not (url.isprintable() and re.fullmatch(r"https?://\S+", url)):
        return None
    # Brackets would let a URL spell out a link that hides where it goes.
    url = re.sub(r"[\[\]()]", lambda found: f"%{ord(found.group()):02X}", url)
    # A shortened URL would lead somewhere else, so a long one is left out.
    return url if len(url) <= MAX_URL_LENGTH else None


def format_match(match: Match) -> str:
    """One match as a message. The limits keep it under Discord's 2000 characters."""
    lines = [f"**{match.score}** · {_plain(match.title, 200)}"]
    place = f" · {_plain(match.location, 100)}" if match.location else ""
    lines.append(_plain(match.company, 100) + place)
    lines.append(_plain(match.reason, 500))
    lines.append(_link(match.url) or "(link left out: not a usable URL)")
    return "\n".join(lines)


def _wait_seconds(response: httpx.Response) -> float:
    try:
        seconds = float(response.headers["Retry-After"])
    except (KeyError, ValueError):
        return DEFAULT_WAIT_SECONDS
    return min(max(seconds, 0.0), MAX_WAIT_SECONDS)


class DiscordChannel:
    """Errors are reported without their text, which would include the secret webhook URL."""

    def __init__(self, client: httpx.Client, webhook_url: str) -> None:
        self._client = client
        self._webhook_url = webhook_url

    def send(self, match: Match) -> None:
        self._deliver(format_match(match))

    def send_status(self, text: str) -> None:
        self._deliver(_plain(text, MAX_STATUS_LENGTH))

    def _deliver(self, content: str) -> None:
        """Send one message, reporting errors as the exceptions in failures.py."""
        try:
            self._post(content)
        except httpx.HTTPStatusError as error:
            status = error.response.status_code
            if status in WEBHOOK_FAILURES:
                failure = ServiceUnusable
            else:
                # A 400 is about this message, so Discord itself is working.
                failure = ItemFailed if status == 400 else ServiceFailed
            raise failure(f"Discord answered {status}") from error
        except (*CONNECT_ERRORS, httpx.InvalidURL) as error:
            raise ServiceUnusable(f"could not reach Discord ({type(error).__name__})") from error
        except httpx.HTTPError as error:
            raise ServiceFailed(f"no answer from Discord ({type(error).__name__})") from error

    def _post(self, content: str) -> None:
        """Send one message, retrying on rate limits, server errors and failures to connect."""
        # Without wait=true, Discord can accept a message, fail to save it and report no error.
        url = httpx.URL(self._webhook_url).copy_merge_params({"wait": "true"})
        # Without allowed_mentions, an "@everyone" in a posting would ping the whole server.
        body = {"content": content, "allowed_mentions": {"parse": []}, "flags": SUPPRESS_EMBEDS}
        for attempt in range(1, MAX_ATTEMPTS + 1):
            wait = 2.0**attempt
            try:
                response = self._client.post(url, json=body)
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
