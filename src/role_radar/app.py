"""Runs each stage: opens what it needs, wires it together and closes it again.

An entry point, such as the command line or a scheduled function, reads the settings and calls
these. They log their progress and return a summary, leaving the entry point to report failure.
"""

import logging
from collections.abc import Callable
from pathlib import Path

import anthropic
import httpx

from role_radar.channels.discord import DiscordChannel
from role_radar.evaluate import Evaluator
from role_radar.failures import FailureGuard
from role_radar.ingest import Ingestor
from role_radar.judges.claude import ClaudeJudge
from role_radar.models.companies import Companies
from role_radar.models.criteria import Criteria
from role_radar.models.summaries import EvaluateSummary, IngestSummary, NotifySummary
from role_radar.notify import Notifier
from role_radar.run import RunSummary
from role_radar.sources import SOURCES
from role_radar.storage import Store

logger = logging.getLogger(__name__)

# httpx logs the URL of every request, and the Discord webhook URL is a secret.
logging.getLogger("httpx").setLevel(logging.WARNING)


def _http_client() -> httpx.Client:
    return httpx.Client(timeout=60, headers={"User-Agent": "role-radar"})


def ingest(db: Path, companies: Companies) -> IngestSummary:
    with Store(db) as store, _http_client() as client:
        sources = {name: source(client) for name, source in SOURCES.items()}
        return Ingestor(store, sources).run(companies)


def evaluate(db: Path, criteria: Criteria, limit: int | None = None) -> EvaluateSummary:
    with Store(db) as store, anthropic.Anthropic() as client:
        return Evaluator(store, ClaudeJudge(client, criteria), criteria).run(limit)


def notify(db: Path, criteria: Criteria, webhook_url: str) -> NotifySummary:
    with Store(db) as store, _http_client() as client:
        channel = DiscordChannel(client, webhook_url)
        return Notifier(store, channel, criteria).run()


def post_status(webhook_url: str, text: str) -> int:
    """Post one line to Discord. A failure is logged, and counted in the result."""
    guard = FailureGuard()
    with _http_client() as client, guard.attempt("status message"):
        DiscordChannel(client, webhook_url).send_status(text)
    return guard.failures


def _attempt[Summary](stage: str, run_stage: Callable[[], Summary]) -> Summary | None:
    """Run one stage. A crash is logged and gives None, so that it does not stop the next stage."""
    try:
        return run_stage()
    except Exception:
        logger.exception(f"{stage} crashed")
        return None


def run(db: Path, companies: Companies, criteria: Criteria, webhook_url: str) -> int:
    """Run every stage, then post how it went to Discord. Returns the number of problems.

    The status is sent even when all is well, so a day without one means the run did not finish.
    """
    summary = RunSummary(
        ingest=_attempt("ingest", lambda: ingest(db, companies)),
        evaluate=_attempt("evaluate", lambda: evaluate(db, criteria)),
        notify=_attempt("notify", lambda: notify(db, criteria, webhook_url)),
    )
    logger.info(summary.describe())
    return len(summary.problems) + post_status(webhook_url, summary.describe())
