# role-radar

A job-search pipeline: ingest postings daily, evaluate them with Claude against the owner's criteria, and notify about matches.

## Intended use

Judge designs against this. Anything built for more than this needs a reason.

- One user, running it for their own job search
- Runs about once a day, unattended
- SQLite on one machine
- Hundreds of companies, tens of thousands of jobs

## Commands

Once the Python package is in place:

- Install: `python -m pip install -e ".[dev]"`
- Check: `ruff check .`, `ruff format --check .`, `pyright` and `pytest`

## Rules

- This repository is public. Keep personal data and secrets out of git, including tests and fixtures. They belong in `.env`, `private/` or `data/`.
- Tests run offline. Fake HTTP responses instead of calling real APIs.

## Design

- The stages (`ingest`, `evaluate`, `notify`) are classes that get their collaborators through the constructor. Vendor code belongs in `sources/`, `judges/` or `channels/`, which report errors with the exceptions in `failures.py`.
- `cli.py` only handles arguments, settings and exit status. Wiring belongs in `app.py`, and SQL in `storage.py`.
- Validate config with pydantic models. Put logic about a model's own data in its methods.
- Types used by several modules go in `models/`. A type used by one module stays there.
- Before writing custom parsing, validation or retry code, look for a library that does it, and say in the PR what you found.
- Propose a short design and wait for the owner's approval before adding a new stage, a new kind of adapter or a storage change.

## Handling review findings

| Finding | Action |
|---|---|
| Bug that a failing test reproduces | Fix it and keep the test |
| Lint, typo, dead code | Fix it |
| Architecture, public behavior, database schema, security trade-off | Comment and let the owner decide |
| Style preference | Drop it, or propose a lint rule |

- Do at most two review rounds. The second checks only the fixes.
- Put fixes in their own commit.
- Never merge. The owner merges.
