"""Command line entry point."""

import argparse
import sys
from pathlib import Path

import httpx

from role_radar import ingest, storage


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="role-radar")
    commands = parser.add_subparsers(dest="command", required=True)
    ingest_parser = commands.add_parser("ingest", help="fetch jobs and store them")
    ingest_parser.add_argument("--companies", type=Path, default=Path("private/companies.yaml"))
    ingest_parser.add_argument("--db", type=Path, default=Path("data/role_radar.db"))
    args = parser.parse_args(argv)

    try:
        companies = ingest.load_companies(args.companies)
    except FileNotFoundError:
        print(f"{args.companies} not found. Copy companies.example.yaml there and edit it.")
        return 2
    except ValueError as error:
        print(error)
        return 2
    if not companies:
        print(f"{args.companies} lists no companies.")
        return 2

    connection = storage.connect(args.db)
    try:
        with httpx.Client(timeout=60, headers={"User-Agent": "role-radar"}) as client:
            failures = ingest.run(connection, companies, client)
    finally:
        connection.close()
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
