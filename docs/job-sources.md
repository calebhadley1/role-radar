# Job source options

Researched in December 2026. APIs and terms change, so check the linked pages again before adding a source.

## Decision

Started with **Greenhouse**, then added **Ashby**.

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

One request per board.

| Source | Board | Open jobs | Median description (characters, as returned) |
|---|---|---|---|
| Greenhouse | anthropic | 736 | 11,654 |
| Greenhouse | databricks | 729 | 7,886 |
| Greenhouse | scaleai | 151 | 8,712 |
| Ashby | openai | 891 | 6,797 |
| Ashby | ramp | 181 | 6,191 |
| Ashby | notion | 174 | 7,703 |
| Lever | palantir | 315 | 1,842 |
| Jobicy | (feed) | 100 returned | 7,455 |
| Remote OK | (feed) | 100 returned | 8,177 |

The Lever figure covers `descriptionPlain` only, so it understates the full posting.

## Ashby details

Checked against the API page and 1,274 live postings from four boards in December 2026.

- **Pay:** 657 of the 662 OpenAI postings with a salary showed no figure in the description, so each pay range is added to it.
- **Remote:** `isRemote` is also true for hybrid jobs. `workplaceType` tells them apart, and is added to the location.
- **Unlisted:** the docs say a posting with `isListed: false` should only be reachable by direct link, so it is skipped.
- **Dates:** `publishedAt` is when a job was last published, so a republished job looks new to `max_posting_age_days`.
- **Company:** the response does not name the company, so the board name is used.

## Possible improvements

| Improvement | When it is worth doing |
|---|---|
| Add a Lever adapter | A company you want is on neither Greenhouse nor Ashby |
| Add a search source such as Adzuna | You want to discover companies you have not listed |
| Deduplicate across sources | As soon as two sources can return the same job |
| Capture salary ranges | Salary becomes a filter. Greenhouse offers `pay_transparency=true` on single-job requests |
| Prune old raw payloads | The database grows too large. The first run stored 1,616 jobs in about 32 MB |

To add a source, write a module in `src/role_radar/sources/` with a class that takes an HTTP client and has a `fetch(board)` method. It returns a `FetchResult`, or raises `ItemFailed` if the board cannot be read. `sources/boards.py` and `sources/html.py` have the parts sources share. Then register it in `sources/__init__.py`, and add a field for it to `Companies` in `models/companies.py`.
