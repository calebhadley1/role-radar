# role-radar

A job-search pipeline that ingests new postings daily, evaluates them with Claude against criteria you choose, and notifies you about the matches.

**Status:** ingestion from Greenhouse and Ashby, evaluation with Claude and Discord notifications work. To run it daily, see [Running daily on Fly.io](docs/deployment.md).

## Goal

1. **Ingest** jobs from job board APIs once a day.
2. **Evaluate and filter** them with Claude. Titles, skills, location, salary and exclusions are all configurable.
3. **Notify** you of matches on Discord.

## Quick start

Requires Python 3.12 or newer. Commands are for PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
New-Item -ItemType Directory -Force private
Copy-Item companies.example.yaml private\companies.yaml
```

Edit `private\companies.yaml` to list the companies you want to follow, then fetch their jobs:

```powershell
.\.venv\Scripts\role-radar.exe ingest
```

Jobs are stored in `data/role_radar.db`. Each run reports new, changed, unchanged and closed jobs per company. A company that fails to load or store is reported and skipped. Postings that cannot be parsed are listed and skipped. Either case makes the command exit with status 1.

To have Claude judge the stored jobs, set your criteria and credentials:

```powershell
Copy-Item criteria.example.yaml private\criteria.yaml
Copy-Item .env.example .env
```

Edit `private\criteria.yaml`. Then either sign in with `ant auth login` ([Anthropic CLI](https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart)) or put an `ANTHROPIC_API_KEY` in `.env`. Try a few jobs first:

```powershell
.\.venv\Scripts\role-radar.exe evaluate --limit 20
```

Without `--limit`, every open job that passes the title filter, is not older than `max_posting_age_days` (if set) and has no verdict is sent to Claude Haiku 5.5, which is billed per use. A job is judged again only if its posting changes; editing your criteria does not rejudge jobs that already have a verdict. Matches are printed and all verdicts are saved in the database. Posting text is written by others and can try to raise its own score, so read a match before relying on it.

To get matches on Discord, [create a webhook](https://support.discord.com/hc/en-us/articles/228383668) for a channel, put its URL in `.env` as `DISCORD_WEBHOOK_URL`, and run:

```powershell
.\.venv\Scripts\role-radar.exe notify
```

Each open match that is not older than `max_posting_age_days` (if set) is sent once, best score first, one message per job, so the first run can send many. A match that fails to send is tried again on the next run. A job is not announced again if its posting changes. Anyone with the webhook URL can post to your channel, so keep it private.

To do all three in order, as a daily run does:

```powershell
.\.venv\Scripts\role-radar.exe run
```

A stage that fails does not stop the next one. The run ends by posting a one-line status to the same Discord channel, whether or not anything matched.

Run the tests with:

```powershell
.\.venv\Scripts\python.exe -m pytest
```

## Configuration

| File | Purpose | Used today |
|---|---|---|
| `private/companies.yaml` | Companies to follow (template: `companies.example.yaml`) | Yes |
| `private/criteria.yaml` | Your search criteria (template: `criteria.example.yaml`) | Yes |
| `.env` | API key and notification settings (template: `.env.example`) | API key and Discord webhook |

## Design notes

- [Job source options](docs/job-sources.md): why ingestion uses Greenhouse and Ashby, and what to add later.
- [Running daily on Fly.io](docs/deployment.md): setting it up, checking on it and changing it.

## Roadmap

- [x] Ingest from Greenhouse and Ashby, with storage and change detection
- [x] Evaluate jobs with Claude
- [x] Notify of matches on Discord
- [ ] Run daily on a schedule

## Private data

This repository is public, so personal information stays out of git:

| What | Where |
|---|---|
| API keys, webhooks, contact details | `.env` |
| Your companies and search criteria | `private/` |
| Resume and other personal files | `private/` |
| Ingested jobs and results | `data/` |
