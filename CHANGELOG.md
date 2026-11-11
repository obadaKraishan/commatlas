# Changelog

All notable changes to this project are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- Project scaffold: uv and hatchling with a src layout, Python 3.10 or later, Apache-2.0, ruff
  and pytest. Runtime dependencies are pyalex (it builds the OpenAlex queries) and requests
  (it carries them).
- CI on GitHub Actions: ruff, the ruff format check and pytest with coverage on Python 3.10 to
  3.13. Every action is pinned to a full commit SHA, and Dependabot proposes updates monthly.
- `commatlas.config`: reads only `OPENALEX_API_KEY`, from the environment or by name from a
  KEY=VALUE secrets file (`COMMATLAS_SECRETS_FILE`), and never loads other names. The
  User-Agent names the client and its libraries; a contact is added only if
  `COMMATLAS_CONTACT` is set.
- `commatlas.usage`: `data/usage_log.csv`, one row per OpenAlex response, retries and errors
  included. Each row has the credits used (from `X-RateLimit-Credits-Used`; 1 credit =
  $0.0001), the daily limit and remaining budget, the result count and the elapsed time. The
  log sums each UTC day's credits.
- `commatlas.client.OpenAlexClient`, which every OpenAlex request goes through:
  - The key goes in the `Authorization` header, never in a URL.
  - A hard stop before a request comes when the day's logged spend, or the spend the server
    reports, would pass $0.80.
  - A per-second 429, 5xx errors and timeouts are retried with capped exponential backoff
    (`Retry-After` is honoured up to 300 s).
  - A daily-budget or "plan upgrade required" 429 stops at once.
- Tests mock every response with `responses` and block sockets, so they never reach the
  network.

