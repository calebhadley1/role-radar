"""Runs each stage: opens what it needs, wires it together and closes it again.

An entry point, such as the command line or a scheduled function, reads the settings and calls
these. They log their progress and return a summary, leaving the entry point to report failure.
"""

import logging
from pathlib import Path

import anthropic
import httpx

from role_radar.channels.discord import DiscordChannel
from role_radar.evaluate import EvaluateSummary, Evaluator
from role_radar.ingest import Ingestor, IngestSummary
from role_radar.judges.claude import ClaudeJudge
from role_radar.models.companies import Companies
from role_radar.models.criteria import Criteria
from role_radar.notify import Notifier, NotifySummary
from role_radar.sources import SOURCES
from role_radar.storage import Store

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
