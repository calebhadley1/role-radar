# role-radar

A job-search pipeline that ingests new postings daily, evaluates them with Claude against criteria you choose, and notifies you about the matches.

**Status:** early planning. No application code yet.

## Goal

1. **Ingest** jobs from job board APIs once a day.
2. **Evaluate and filter** them with Claude. Titles, skills, location, salary and exclusions are all configurable.
3. **Notify** you of matches by email, SMS or Discord.

## Configuration

Copy `criteria.example.yaml` to `private/criteria.yaml` and set your own search criteria. Copy `.env.example` to `.env` and add your API keys and notification settings.

## Open decisions

- [ ] Stack: plain Python, Pydantic AI, LangChain or n8n
- [ ] Job sources and their terms of use
- [ ] Criteria format and scoring
- [ ] Notification channel
- [ ] Storage and deduplication
- [ ] Scheduling and hosting

## Private data

This repository is public, so personal information stays out of git:

| What | Where |
|---|---|
| API keys, webhooks, contact details | `.env` |
| Your search criteria | `private/criteria.yaml` |
| Resume and other personal files | `private/` |
| Ingested jobs and results | `data/` |
