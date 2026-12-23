# aicontrib

[![CI](https://github.com/Adeeb5/aicontrib/actions/workflows/ci.yml/badge.svg)](https://github.com/Adeeb5/aicontrib/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/aicontrib.svg)](https://pypi.org/project/aicontrib/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)

Lint AI disclosures in commits and pull requests against your project's AI contribution policy.

Many projects now require an `Assisted-by: Tool:Model` commit trailer, a disclosure in the PR
description, or nothing at all. `aicontrib` checks that what contributors actually wrote follows the
rule you picked, and it plugs into pre-commit and GitHub Actions.

- **Zero dependencies**, Python 3.11+ (uses the standard library's `tomllib`).
- **Presets modelled on real policies** used today by Mastodon, Nextcloud, Nixpkgs, Stan, Elixir,
  Docker, Moby, Syncthing, DNSCrypt and Valkey.
- **Never guesses:** a commit with no attribution is not flagged. The tool checks the shape and
  placement of declarations, and reports the gaps you can actually verify.

## Install

```bash
pip install aicontrib        # or: uvx aicontrib, pipx run aicontrib
```

## Quick start

```bash
cd your-repo
aicontrib init --mode assisted-by-trailer   # writes .aicontrib.toml
aicontrib check                              # checks HEAD~1..HEAD
aicontrib check origin/main..HEAD --pr-body pr.md
cat pr.md | aicontrib check --pr-body -       # read the PR description from stdin
```

Example output:

```
error: BODY_DISCLOSURE_MISSING: Commits declare AI involvement but the PR description does not disclose it.
aicontrib: 1 error(s), 0 warning(s) in 3 commit(s), mode=assisted-by-trailer
```

Exit code is `1` when there are errors, `0` otherwise. Use `--json` for machine-readable output,
`--strict` to treat warnings as errors, and `GITHUB_ACTIONS=true` to get workflow annotations.

## Preflight a repository before writing code

`aicontrib preflight` reads a GitHub repository (and optionally an issue) and says whether a pull
request is worth your time: `GO`, `CAUTION` or `STOP`.

```bash
aicontrib preflight mistralai/mistral-common 601
aicontrib preflight https://github.com/study8677/repobrain 339 --json
```

It reports:

- pull requests disabled, archived or missing repositories;
- contributing docs that limit pull requests to collaborators;
- the project's AI policy mapped to an `aicontrib` preset, with the exact lines it relied on;
- CLA / DCO requirements, agent instruction files (`AGENTS.md`, `CLAUDE.md`) and rules that ask for
  a maintainer to assign or approve first;
- whether recent merged pull requests came from outside contributors;
- whether the issue is closed, assigned, already referenced by an open pull request, claimed in a
  comment, or if the reporter offered to send a patch.

Set `GITHUB_TOKEN` (or pass `--token`) to raise the API rate limit. Exit codes: `0` GO, `1`
CAUTION, `2` STOP or a usage/network error.

## Presets

| Mode | What it enforces | Projects using a matching policy |
| --- | --- | --- |
| `allow` | Nothing; warns only when an `Assisted-by` value looks incomplete | Valkey, Debian (GR 2026) |
| `assisted-by-trailer` | Commits that declare AI use must carry `Assisted-by: Tool:Model`; the PR description must disclose AI use | Mastodon, Nextcloud, Nixpkgs, Stan, Elixir |
| `disclose-in-body` | Disclosure lives in the PR description; commit trailers must not attribute the tool | Docker, Moby |
| `forbid` | Any AI declaration in commits or the PR description is an error | Syncthing, DNSCrypt doh-server, Pallets |

Presets are a starting point. Every switch can be overridden in `.aicontrib.toml`:

```toml
mode = "assisted-by-trailer"
require_body_disclosure = true
ignore_authors = ["dependabot[bot]", "renovate[bot]"]
```

`pyproject.toml` works too:

```toml
[tool.aicontrib]
mode = "disclose-in-body"
```

## Checks

| Code | Level | Meaning |
| --- | --- | --- |
| `AI_FORBIDDEN` | error | AI attribution found while the project forbids AI-written work |
| `TRAILER_NOT_ALLOWED` | error | Policy wants disclosure in the PR body, but a commit attributes the tool |
| `ASSISTED_BY_MISSING` | error | Commit or PR declares AI use without the required `Assisted-by: Tool:Model` trailer |
| `ASSISTED_BY_FORMAT` | error/warning | Trailer value is not `Tool:Model` (error in `assisted-by-trailer`, warning elsewhere) |
| `BODY_DISCLOSURE_MISSING` | error | Commits declare AI involvement but the PR body does not disclose it |

## Use it in CI

### GitHub Actions

Use the bundled composite action:

```yaml
name: ai-policy
on: [pull_request]
permissions:
  contents: read
jobs:
  aicontrib:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: Adeeb5/aicontrib@v0.3.1
        with:
          # optional: base: origin/main
          strict: "true"
```

The action reads the PR description from the event payload automatically when
`GITHUB_ACTIONS=true`. You can also run the CLI directly:

```yaml
      - run: pipx run aicontrib check --base origin/${{ github.base_ref }} --strict
```

### pre-commit

```yaml
repos:
  - repo: https://github.com/Adeeb5/aicontrib
    rev: v0.3.1
    hooks:
      - id: aicontrib
```

## Limits

`aicontrib` can see declarations, not authorship. It cannot prove AI was not used in a commit with
no trailer, and it does not call any model. The goal is to make honest disclosure easy to get right
and cheap to verify.

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for local development
and disclosure expectations.

## Development

```bash
python -m venv .venv && .venv/bin/pip install -e . pytest
.venv/bin/pytest -q
```

MIT licensed.
