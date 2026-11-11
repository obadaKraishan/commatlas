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
