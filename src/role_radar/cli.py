"""Command line entry point."""

import argparse
import os
import sys
from pathlib import Path

import anthropic
import httpx
from dotenv import dotenv_values

from role_radar.claude import ClaudeJudge
from role_radar.criteria import Criteria, load_criteria
from role_radar.discord import DiscordChannel
from role_radar.evaluate import Evaluator
from role_radar.ingest import Ingestor, load_companies
from role_radar.notify import Notifier
from role_radar.sources import SOURCES
from role_radar.storage import Store


def _positive(text: str) -> int:
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


def _load_env_file() -> None:
    """Add settings from .env. Variables already set win, and blank entries are ignored."""
    for name, value in dotenv_values(".env").items():
        if value:
            os.environ.setdefault(name, value)


def _ingest(args: argparse.Namespace) -> int:
    try:
        companies = load_companies(args.companies)
    except FileNotFoundError:
        print(f"{args.companies} not found. Copy companies.example.yaml there and edit it.")
        return 2
    except ValueError as error:
        print(error)
        return 2
    if not companies:
        print(f"{args.companies} lists no companies.")
        return 2

    with (
        Store(args.db) as store,
        httpx.Client(timeout=60, headers={"User-Agent": "role-radar"}) as client,
    ):
        sources = {name: source(client) for name, source in SOURCES.items()}
        failures = Ingestor(store, sources).run(companies)
    return 1 if failures else 0


def _load_criteria(path: Path) -> Criteria | None:
    """The criteria, or None after printing what is wrong with the file."""
    try:
        return load_criteria(path)
    except FileNotFoundError:
        print(f"{path} not found. Copy criteria.example.yaml there and edit it.")
    except ValueError as error:
        print(error)
    return None


def _evaluate(args: argparse.Namespace) -> int:
    criteria = _load_criteria(args.criteria)
    if criteria is None:
        return 2

    _load_env_file()
    with (
        Store(args.db) as store,
        anthropic.Anthropic() as client,
    ):
        failures = Evaluator(store, ClaudeJudge(client, criteria), criteria).run(args.limit)
    return 1 if failures else 0


def _notify(args: argparse.Namespace) -> int:
    _load_env_file()
    webhook_url = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not webhook_url.startswith("https://"):
        print("Set DISCORD_WEBHOOK_URL in .env to your channel's https:// webhook URL.")
        return 2
    criteria = _load_criteria(args.criteria)
    if criteria is None:
        return 2

    with (
        Store(args.db) as store,
        httpx.Client(timeout=60, headers={"User-Agent": "role-radar"}) as client,
    ):
        channel = DiscordChannel(client, webhook_url)
        failures = Notifier(store, channel, criteria.max_posting_age_days).run()
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="role-radar")
    commands = parser.add_subparsers(dest="command", required=True)

    ingest_parser = commands.add_parser("ingest", help="fetch jobs and store them")
    ingest_parser.add_argument("--companies", type=Path, default=Path("private/companies.yaml"))
    ingest_parser.set_defaults(handler=_ingest)

    evaluate_parser = commands.add_parser("evaluate", help="judge stored jobs with Claude")
    evaluate_parser.add_argument("--limit", type=_positive, help="judge at most this many jobs")
    evaluate_parser.set_defaults(handler=_evaluate)

    notify_parser = commands.add_parser("notify", help="send new matches to Discord")
    notify_parser.set_defaults(handler=_notify)

    for command in (evaluate_parser, notify_parser):
        command.add_argument("--criteria", type=Path, default=Path("private/criteria.yaml"))
    for command in (ingest_parser, evaluate_parser, notify_parser):
        command.add_argument("--db", type=Path, default=Path("data/role_radar.db"))
    args = parser.parse_args(argv)

    # A posting can hold characters the console cannot show; that must not end an unattended run.
    # There is no stdout without a console, as under pythonw.
    if sys.stdout is not None:
        sys.stdout.reconfigure(errors="replace")
    return args.handler(args)


if __name__ == "__main__":
    sys.exit(main())
