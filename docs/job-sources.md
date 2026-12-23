# Job source options

Researched in December 2026. APIs and terms change, so check the linked pages again before adding a source.

## Decision

Start with **Greenhouse**, and add **Ashby** next.

Greenhouse needs no key, returns full job descriptions and serves the employer's own posting. Full descriptions matter most here, because the evaluator can only judge what it is given.

**Main limitation:** there is no search across the market. Each request covers one company, so we only find jobs at companies on the list.

## Comparison

| Source | Coverage | Auth | Full description | Notes |
|---|---|---|---|---|
| Greenhouse | One company per request | None | Yes, with `content=true` | Rate limit exists but no number is published |
| Ashby | One company per request | None | Yes, HTML and plain text | Has `isRemote` and compensation fields |
| Lever | One company per request | None | Yes, split across several fields | Only the application POST has a published rate limit |
| Adzuna | Search across employers | Free key | Third-party guides say snippets only | Terms require a commercial license to use full descriptions |
| USAJOBS | US federal jobs | Free key | Yes, with `Fields=full` | Most permissive terms reviewed |
| Jobicy, Remote OK | Remote jobs | None | Yes | Attribution and link-back conditions |
| Remotive, Himalayas | Remote jobs | Not checked | Not checked | Reported as restrictive |
| LinkedIn, Indeed | n/a | n/a | n/a | No open job search API |

## Terms of use

Read from the provider's own pages:

- **Greenhouse** ([docs](https://docs.greenhouse.io/job-board.html)): reading jobs needs no authentication. No restriction on reading them was found on the API page, which is not the same as explicit permission.
- **Ashby** ([docs](https://developers.ashbyhq.com/docs/public-job-posting-api)): no terms stated on the API page. It is described as a way to populate your own careers page.
- **Lever** ([README](https://github.com/lever/postings-api)): notes that published postings are publicly viewable and may be scraped by third parties. No API usage terms found there.
- **Adzuna** ([terms](https://developer.adzuna.com/docs/terms_of_service)): personal job search is a permitted use. Commercial analysis, resale and use of full descriptions need a commercial license. Attribution is required. Limits are shown in your account.
- **USAJOBS** ([terms](https://developer.usajobs.gov/guides/terms-of-service)): public data may be stored, analyzed and redistributed. API keys must not be shared.

Taken from third-party write-ups and **not verified**:

- **Jobicy and Remote OK:** credit the source and link back to the original listing. Jobicy asks for no more than about one pull an hour.
- **Remotive and Himalayas:** restrict redistribution or automated use.
- **LinkedIn** ([overview](https://jobspipe.dev/guides/linkedin-jobs-api)): job APIs are for partners, and the user agreement prohibits scraping.
- **Indeed** ([overview](https://dev.to/pikacho/indeed-api-in-2026-what-indeed-offers-developers-and-how-to-get-job-postings-data-4m3)): the old job search API has been retired.
- **Adzuna snippets** ([guide](https://jobspipe.dev/blog/adzuna-api)).

## Endpoints

| Source | Endpoint |
|---|---|
| Greenhouse | `https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true` |
| Ashby | `https://api.ashbyhq.com/posting-api/job-board/{board}?includeCompensation=true` |
| Lever | `https://api.lever.co/v0/postings/{company}?mode=json` |

## Live test

One request per board. "Matching titles" is a rough search for AI, ML and data platform titles, used only to gauge volume.

| Source | Board | Open jobs | Median description (characters, as returned) | Matching titles |
|---|---|---|---|---|
| Greenhouse | anthropic | 736 | 11,654 | 96 |
| Greenhouse | databricks | 729 | 7,886 | 59 |
| Greenhouse | scaleai | 151 | 8,712 | 34 |
| Ashby | openai | 891 | 6,797 | 145 |
| Ashby | ramp | 181 | 6,191 | 6 |
| Ashby | notion | 174 | 7,703 | 5 |
| Lever | palantir | 315 | 1,842 | 9 |
| Jobicy | (feed) | 100 returned | 7,455 | 10 |
| Remote OK | (feed) | 100 returned | 8,177 | 6 |

The Lever figure covers `descriptionPlain` only, so it understates the full posting.

## Possible improvements

| Improvement | When it is worth doing |
|---|---|
| Add an Ashby adapter | A company you want is not on Greenhouse |
| Add a Lever adapter | Same, for Lever |
| Add a search source such as Adzuna | You want to discover companies you have not listed |
| Deduplicate across sources | As soon as two sources can return the same job |
| Capture salary ranges | Salary becomes a filter. Greenhouse offers `pay_transparency=true` on single-job requests |
| Prune old raw payloads | The database grows too large. The first run stored 1,616 jobs in about 32 MB |

To add a source, write a module in `src/role_radar/sources/` with a `fetch(board, client)` function that returns a `FetchResult`, then register it in `sources/__init__.py`.
