# Review guidelines

Report a finding only with a file and line, a concrete failure or cost, and the smallest fix. "No findings" is a valid result. See `CLAUDE.md` for intended use.

## Correctness

- A failure must not pass silently. Runs are unattended.
- One bad record or source must not stop the rest.
- Bad or partial input must not destroy or wrongly close stored data.

## Security

- Treat job postings and API responses as untrusted, especially anything sent to a model. Posting text must not be able to change instructions or trigger actions.
- No secrets or personal data in code, logs, tests or fixtures.
- Flag each new dependency and say why it is needed.

## Architecture

- Is this the simplest design that serves the intended use?
- Flag layers, options and abstractions with only one use and no planned second one.
- Flag compatibility or migration code where a one-off step would do.

## Code

- Each module, class and function has one clear job. Keep fetching, parsing, storage and command line handling apart.
- Flag handling for conditions that cannot happen. Validate at the edges: config files and API responses.

## Tests

- A behavior change needs a test that would fail without it.
- Unit tests for parsing and decision logic. Integration tests for the path from a fake HTTP response to SQLite.
- Failure paths count: errors, retries, empty and malformed input.
- Flag tests that only repeat the implementation.
