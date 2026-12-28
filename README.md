# role-radar

[![CI](https://github.com/calebhadley1/role-radar/actions/workflows/ci.yml/badge.svg)](https://github.com/calebhadley1/role-radar/actions/workflows/ci.yml)

An unattended pipeline that reads hundreds of company job boards every day, uses Claude to judge each relevant posting against my criteria, and sends the matches to Discord. I built it for my own job search, and it is deployed on Fly.io.

**Stack:** Python 3.12+ · Claude API (structured outputs) · SQLite · Pydantic · Typer · httpx · Docker · Fly.io · GitHub Actions · pytest, Ruff and Pyright

**First production run:** 302 job boards → 26,705 open jobs → 172 sent to Claude → 18 matches delivered, in under 12 minutes with no failures.

## How it works

```mermaid
flowchart LR
    boards["Greenhouse and<br/>Ashby job boards"] --> ingest
    subgraph run["Daily run"]
        ingest["Ingest<br/>detect changes"] --> evaluate["Evaluate<br/>filter, then judge"] --> notify["Notify<br/>best match first"]
    end
    ingest <--> db[("SQLite")]
    evaluate <--> db
    notify <--> db
    evaluate <--> claude["Claude API"]
    notify --> discord["Discord"]
```

1. **Ingest** fetches every board, stores each posting, and works out which jobs are new, changed or closed.
2. **Evaluate** applies cheap title and age filters first. Claude judges what is left and returns a match decision, a 0–100 score and a short reason.
3. **Notify** posts each match once, then a one-line status for the whole run.

A match looks like this (example data):

> **88** · Senior Data Engineer<br>
> Example Co · Remote, US<br>
> Python and AWS pipeline work, open across the US, with a salary range above the minimum.<br>
> `https://example.com/jobs/123`

## Engineering highlights

- **Low LLM cost.** Local filters cut the first run's Claude calls by more than 99%. Verdicts are saved against a hash of the posting's content, so a job is judged again only if it changes.
- **Failures stay contained.** A bad posting, board or stage does not stop the rest. Adapters translate vendor errors into three types (this item failed, the service failed, the service is unusable), and a shared guard uses them to decide whether to carry on or stop before wasting calls.
- **Untrusted input is treated that way.** Postings are written by strangers, so they are kept apart from the model's instructions, and its answers are validated against a schema. Text sent to Discord is escaped so it cannot ping people or disguise links.
- **Partial data does no damage.** Each board is saved in one transaction. A posting that cannot be parsed is never mistaken for a closed job.
- **Safe to rerun.** Sent matches are recorded and failed ones are retried on the next run.
- **Boundaries are enforced, not just described.** Lint rules restrict the Claude SDK, HTTP client and SQLite to the modules that own them, so a new job source is one adapter, one line to register it and one config field.
- **Tested offline.** More than 200 test cases run against fake HTTP services, covering outages, rate limits, malformed responses and crashes. CI runs them on two Python versions, along with linting, format and type checks and an image build.

## Design decisions

| Decision | Why |
|---|---|
| SQLite on one volume | One user and one run a day do not need a database server |
| A scheduled machine that exits | Compute is paid for only while it runs, so hosting should cost about $1 a month |
| Public job board APIs, not scraping | They return structured data with full descriptions in one request per board |
| A status message after every run | It doubles as a heartbeat: no message means something is wrong |

More detail: [choosing job sources](docs/job-sources.md) and [running on Fly.io](docs/deployment.md).

## Project layout

```text
src/role_radar/
  ingest.py, evaluate.py, notify.py   the three stages
  sources/, judges/, channels/        adapters for job boards, Claude and Discord
  models/                             types shared between modules
  storage.py                          all SQL
  failures.py                         error types and the guard that acts on them
  app.py, cli.py                      wiring and the command line
```

## Run it yourself

Requires Python 3.12 or newer. Commands are for macOS and Linux.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
mkdir -p private
cp companies.example.yaml private/companies.yaml
cp criteria.example.yaml private/criteria.yaml
cp .env.example .env
```

Then fill in the three files. `.env` and `private/` are ignored by git, as is `data/`, where the database goes.

| File | What to set |
|---|---|
| `private/companies.yaml` | The Greenhouse and Ashby boards to follow |
| `private/criteria.yaml` | Titles, requirements, dealbreakers, location, salary and maximum posting age |
| `.env` | An `ANTHROPIC_API_KEY` (or sign in with `ant auth login`) and a [Discord webhook](https://support.discord.com/hc/en-us/articles/228383668) URL |

Try the stages one at a time. Claude is billed per use, so start with a small limit:

```bash
role-radar ingest
role-radar evaluate --limit 20
role-radar notify
```

Or do everything, as the daily run does:

```bash
role-radar run
```

Good to know:

- Without a limit, the first run judges every recent job that passes the title filter and announces every match.
- Editing your criteria does not rejudge jobs that already have a verdict.
- A command exits with status 1 if anything failed, and 2 if a setting is missing or invalid.
- A posting can still try to talk up its own score, so read a match before relying on it.
- Anyone with the webhook URL can post to your channel, so keep it private.

Run the checks with `ruff check .`, `ruff format --check .`, `pyright` and `pytest`.

## What's next

- More job sources, starting with a check of which systems the companies I am missing use
- Removing duplicates once two sources can return the same job
- Pruning old raw postings as the database grows
