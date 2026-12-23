# aicontrib

[![CI](https://github.com/Adeeb5/aicontrib/actions/workflows/ci.yml/badge.svg)](https://github.com/Adeeb5/aicontrib/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/aicontrib.svg)](https://pypi.org/project/aicontrib/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)

Lint AI disclosures in commits and pull requests against your project's AI contribution policy.

![aicontrib checking a commit and PR description](docs/demo.gif)

Many projects now require an `Assisted-by: Tool:Model` commit trailer, a disclosure in the PR
description, or nothing at all. `aicontrib` checks that what contributors actually wrote follows the
rule you picked, and it plugs into pre-commit and GitHub Actions.

- **Zero dependencies**, Python 3.11+ (uses the standard library's `tomllib`).
- **Presets modelled on real policies** used today by Mastodon, Nextcloud, Nixpkgs, Stan, Elixir,
  Docker, Moby, Syncthing, DNSCrypt and Valkey.
- **Never guesses:** a commit with no attribution is not flagged. The tool checks the shape and
  placement of declarations, and reports the gaps you can actually verify.
- **Specified and measured:** a versioned [specification](SPEC.md), conformance vectors, a labelled
  detection benchmark and a repository audit command.

## Install

```bash
pip install aicontrib        # also installs aicontrib-mcp; or: uvx aicontrib, pipx run aicontrib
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

## Policy registry

`aicontrib` ships a curated registry of published AI contribution policies: one JSON file per
project with the preset it maps to, the source URL, a verbatim quote and the date it was
retrieved. The schema is in [`src/aicontrib/registry/schema.json`](src/aicontrib/registry/schema.json).

```bash
aicontrib policy list                       # all projects and their presets
aicontrib policy show mastodon              # id, project name, repo or org all resolve
aicontrib policy show nextcloud/server --toml
aicontrib policy export nixpkgs --out .aicontrib.toml
aicontrib policy verify                     # re-fetch every source, check the quote is still there
```

`policy export` writes a ready-to-use `.aicontrib.toml` with the source URL, quote and retrieval
date in the comments, so the configuration can be audited later. `policy verify` is the provenance
check: it fetches each policy source (GitHub blob URLs are read through
`raw.githubusercontent.com`) and fails when a quote no longer appears, which is your signal that
the project changed its policy. Run it on a schedule to keep the registry honest.

To add a project, copy an existing entry in `src/aicontrib/registry/`, quote a sentence from the
policy verbatim, and run `aicontrib policy verify <id>` before opening the pull request.

## Audit, benchmark and specification

`aicontrib audit` measures how a repository actually declares AI help over a commit range:

```bash
aicontrib audit HEAD~100..HEAD
aicontrib audit --mode forbid --json
```

```
aicontrib audit: range=HEAD~100..HEAD mode=assisted-by-trailer
commits: 42 (ignored authors: 3)
AI declared: 18 (42.9% adoption)
declared commits passing policy: 15/18 (83.3% compliance)
commits with no errors: 39/42 (92.9%)
findings: 3 error(s), 0 warning(s)
by code: ASSISTED_BY_FORMAT=2, BODY_DISCLOSURE_MISSING=1
tools: ClaudeCode=10, Codex=4, Copilot=2
```

It is commit-only: PR descriptions are not available, so body-disclosure checks do not run.

`aicontrib benchmark` scores the detector against the bundled 143-item hand-labelled corpus (60
commits, 83 PR descriptions; 68 positives, 75 negatives):

```bash
aicontrib benchmark          # precision/recall/F1 overall, per kind, misclassified list
aicontrib benchmark --json
aicontrib benchmark --fail-on-error   # exit 1 on any misclassification
```

[`SPEC.md`](SPEC.md) is the version 1.0 specification: attribution artifacts, the `Assisted-by:
Tool:Model` grammar, the five presets, all check codes, audit metrics, benchmark fields and the
conformance format. The bundled vectors run with:

```bash
aicontrib conformance         # 47/47 vectors passed
aicontrib spec                # spec version, presets and check codes
```

## Agent-native: MCP server, Claude Code and Codex

`pip install aicontrib` also installs `aicontrib-mcp`, a zero-dependency Model Context Protocol
server over stdio (newline-delimited JSON-RPC). Coding agents can check a repository before they
spend tokens on it, look up its policy, compose disclosure text and lint their draft commit and PR
description before pushing.

| Tool | Purpose |
| --- | --- |
| `preflight_repository` | GO / CAUTION / STOP for a repository and issue before writing code |
| `lookup_policy` | Published policy from the registry: preset, verbatim quote, `.aicontrib.toml` |
| `compose_disclosure` | Exact commit trailer and PR body line for a preset |
| `check_disclosure` | Check a draft commit message or PR description, with findings |

Try it by hand:

```bash
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' | aicontrib-mcp
```

Set `GITHUB_TOKEN` in the server environment to raise the GitHub API rate limit for
`preflight_repository`.

### Claude Code

The Claude Code plugin lives in [`integrations/claude-code/aicontrib`](integrations/claude-code/aicontrib)
and is published through the marketplace manifest in [`.claude-plugin/marketplace.json`](.claude-plugin/marketplace.json).
It wires the MCP server and an `aicontrib-policy` skill that tells the agent to preflight, look up
the policy, compose disclosure and check the draft before pushing.

```text
/plugin marketplace add Adeeb5/aicontrib
/plugin install aicontrib@aicontrib
```

Or add the server without the plugin: `claude mcp add aicontrib -- aicontrib-mcp`.

### Codex

Codex reads stdio MCP servers from `config.toml`. Copy the block from
[`integrations/codex/config.toml.example`](integrations/codex/config.toml.example):

```toml
[mcp_servers.aicontrib]
command = "aicontrib-mcp"
args = []
```

and append the workflow block in [`integrations/codex/AGENTS.md`](integrations/codex/AGENTS.md) to
your `AGENTS.md` so Codex calls the tools before writing code and before pushing.

## Presets

| Mode | What it enforces | Projects using a matching policy |
| --- | --- | --- |
| `allow` | Nothing; warns only when an `Assisted-by` value looks incomplete | Valkey, Debian (GR 2026), Podman, systemd |
| `assisted-by-trailer` | Commits that declare AI use must carry `Assisted-by: Tool:Model`; the PR description must disclose AI use | Mastodon, Nextcloud, Nixpkgs, Elixir |
| `disclose` | Disclosure required in the PR body or text; commit trailers are optional | OpenTelemetry, Caddy, ESLint, Julia, Stan, WordPress |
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
      - uses: Adeeb5/aicontrib@v1.0.0
        with:
          # optional: base: origin/main
          strict: "true"
```

The action reads the PR description from the event payload automatically when
`GITHUB_ACTIONS=true`. You can also run the CLI directly:

```yaml
      - run: pipx run aicontrib check --base origin/${{ github.base_ref }} --strict
```

### SARIF and pull request comments

`aicontrib check --format sarif` emits SARIF 2.1.0 for GitHub code scanning, with one rule per
finding code:

```bash
aicontrib check --base origin/main --format sarif --output aicontrib.sarif
```

The action can upload that file and keep a single PR comment up to date (found by an HTML marker,
so re-runs update the same comment instead of spamming):

```yaml
permissions:
  contents: read
  pull-requests: write       # for the comment input
  security-events: write     # for the sarif input
# ...
      - uses: Adeeb5/aicontrib@v1.0.0
        with:
          strict: "true"
          comment: "true"    # or run `aicontrib comment --report report.json` yourself
          sarif: "true"      # also exposed as the sarif-file output
```

### pre-commit

```yaml
repos:
  - repo: https://github.com/Adeeb5/aicontrib
    rev: v1.0.0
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
