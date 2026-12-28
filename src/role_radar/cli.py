"""Command line entry point: reads arguments and settings, and reports failure as exit status."""

import io
import logging
import os
import sys
from pathlib import Path
from typing import Annotated

import typer
from dotenv import dotenv_values
from pydantic import BaseModel

from role_radar import app
from role_radar.config import load_config
from role_radar.models.companies import Companies
from role_radar.models.criteria import Criteria


class UsageError(Exception):
    """The command cannot start until the user fixes something."""


# Plain output and tracebacks: this runs unattended, and its output is read in logs.
commands = typer.Typer(add_completion=False, rich_markup_mode=None, pretty_exceptions_enable=False)

CompaniesFile = Annotated[Path, typer.Option("--companies")]
CriteriaFile = Annotated[Path, typer.Option("--criteria")]
Database = Annotated[Path, typer.Option("--db")]

COMPANIES = Path("private/companies.yaml")
CRITERIA = Path("private/criteria.yaml")
DATABASE = Path("data/role_radar.db")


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


def _exit_on(failed: int) -> None:
    if failed:
        raise typer.Exit(1)


@commands.command()
def ingest(companies: CompaniesFile = COMPANIES, db: Database = DATABASE) -> None:
    """Fetch jobs and store them."""
    loaded = _read(companies, Companies, "companies.example.yaml")
    _exit_on(app.ingest(db, loaded).failed)


@commands.command()
def evaluate(
    criteria: CriteriaFile = CRITERIA,
    db: Database = DATABASE,
    limit: Annotated[int | None, typer.Option(min=1, help="Judge at most this many jobs.")] = None,
) -> None:
    """Judge stored jobs with Claude."""
    loaded = _read(criteria, Criteria, "criteria.example.yaml")
    _load_env_file()
    _exit_on(app.evaluate(db, loaded, limit).failed)


@commands.command()
def notify(criteria: CriteriaFile = CRITERIA, db: Database = DATABASE) -> None:
    """Send new matches to Discord."""
    _load_env_file()
    webhook_url = _webhook_url()
    loaded = _read(criteria, Criteria, "criteria.example.yaml")
    _exit_on(app.notify(db, loaded, webhook_url).failed)


@commands.command()
def run(
    companies: CompaniesFile = COMPANIES,
    criteria: CriteriaFile = CRITERIA,
    db: Database = DATABASE,
) -> None:
    """Ingest, evaluate and notify, then post a status."""
    _load_env_file()
    webhook_url = _webhook_url()
    try:
        loaded_companies = _read(companies, Companies, "companies.example.yaml")
        loaded_criteria = _read(criteria, Criteria, "criteria.example.yaml")
    except UsageError:
        # Without the reason, which can quote the private files.
        app.post_status(
            webhook_url,
            "Run could not start: the companies or criteria file is missing or invalid. "
            "The log says why.",
        )
        raise
    _exit_on(app.run(db, loaded_companies, loaded_criteria, webhook_url))


def _log_to_console() -> None:
    # A posting can hold characters the console cannot show; that must not end an unattended run.
    # There is no stdout without a console, as under pythonw.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="replace")
    logger = logging.getLogger("role_radar")
    logger.setLevel(logging.INFO)
    logger.handlers = [logging.StreamHandler(sys.stdout)]


def main(argv: list[str] | None = None) -> int:
    _log_to_console()
    try:
        commands(argv, prog_name="role-radar")
    except UsageError as error:
        print(error)
        return 2
    except SystemExit as stop:
        # Typer always ends by exiting; return the status instead.
        return stop.code if isinstance(stop.code, int) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
