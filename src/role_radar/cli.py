"""Command line entry point: reads arguments and settings, and reports failure as exit status."""

import argparse
import io
import logging
import os
import sys
from pathlib import Path

from dotenv import dotenv_values
from pydantic import BaseModel

from role_radar import app
from role_radar.config import load_config
from role_radar.models.companies import Companies
from role_radar.models.criteria import Criteria


class UsageError(Exception):
    """The command cannot start until the user fixes something."""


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


def _read[Model: BaseModel](path: Path, model: type[Model], template: str) -> Model:
    try:
        return load_config(path, model)
    except FileNotFoundError as error:
        raise UsageError(f"{path} not found. Copy {template} there and edit it.") from error
    except ValueError as error:
        raise UsageError(str(error)) from error


def _webhook_url() -> str:
    url = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not url.startswith("https://"):
        raise UsageError("Set DISCORD_WEBHOOK_URL in .env to your channel's https:// webhook URL.")
    return url


def _ingest(args: argparse.Namespace) -> int:
    companies = _read(args.companies, Companies, "companies.example.yaml")
    return app.ingest(args.db, companies).failed


def _evaluate(args: argparse.Namespace) -> int:
    criteria = _read(args.criteria, Criteria, "criteria.example.yaml")
    _load_env_file()
    return app.evaluate(args.db, criteria, args.limit).failed


def _notify(args: argparse.Namespace) -> int:
    _load_env_file()
    webhook_url = _webhook_url()
    criteria = _read(args.criteria, Criteria, "criteria.example.yaml")
    return app.notify(args.db, criteria, webhook_url).failed


def _run(args: argparse.Namespace) -> int:
    _load_env_file()
    webhook_url = _webhook_url()
    try:
        companies = _read(args.companies, Companies, "companies.example.yaml")
        criteria = _read(args.criteria, Criteria, "criteria.example.yaml")
    except UsageError:
        # Without the reason, which can quote the private files.
        app.post_status(
            webhook_url,
            "Run could not start: the companies or criteria file is missing or invalid. "
            "The log says why.",
        )
        raise
    return app.run(args.db, companies, criteria, webhook_url)


def _log_to_console() -> None:
    # A posting can hold characters the console cannot show; that must not end an unattended run.
    # There is no stdout without a console, as under pythonw.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="replace")
    logger = logging.getLogger("role_radar")
    logger.setLevel(logging.INFO)
    logger.handlers = [logging.StreamHandler(sys.stdout)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="role-radar")
    commands = parser.add_subparsers(dest="command", required=True)

    ingest_parser = commands.add_parser("ingest", help="fetch jobs and store them")
    ingest_parser.set_defaults(handler=_ingest)

    evaluate_parser = commands.add_parser("evaluate", help="judge stored jobs with Claude")
    evaluate_parser.add_argument("--limit", type=_positive, help="judge at most this many jobs")
    evaluate_parser.set_defaults(handler=_evaluate)

    notify_parser = commands.add_parser("notify", help="send new matches to Discord")
    notify_parser.set_defaults(handler=_notify)

    run_parser = commands.add_parser("run", help="ingest, evaluate and notify, then post a status")
    run_parser.set_defaults(handler=_run)

    for command in (ingest_parser, run_parser):
        command.add_argument("--companies", type=Path, default=Path("private/companies.yaml"))
    for command in (evaluate_parser, notify_parser, run_parser):
        command.add_argument("--criteria", type=Path, default=Path("private/criteria.yaml"))
    for command in (ingest_parser, evaluate_parser, notify_parser, run_parser):
        command.add_argument("--db", type=Path, default=Path("data/role_radar.db"))
    args = parser.parse_args(argv)

    _log_to_console()
    try:
        failed = args.handler(args)
    except UsageError as error:
        print(error)
        return 2
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
