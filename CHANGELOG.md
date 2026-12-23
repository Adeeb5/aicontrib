# Changelog

## 1.0.0 - 2026-12-23

- **Specification**: `SPEC.md` documents version 1.0 of the attribution model, the
  `Assisted-by: Tool:Model` grammar, the five presets, every check code, audit metrics, benchmark
  fields and the conformance format. `aicontrib spec [--json]` prints the machine-readable summary.
- **Conformance suite**: 47 vectors in `src/aicontrib/conformance.json` covering detection and
  policy evaluation, run by `aicontrib conformance [--file PATH] [--json]` (exit 1 on failure).
- **Detection fixes found by the vectors**: pull request descriptions with blockquoted or bulleted
  trailers (`> Assisted-by: ...`) are now recognised; `forbid` and `assisted-by-trailer` now treat a
  prose disclosure in the PR description as a declaration (so `AI_FORBIDDEN` and
  `ASSISTED_BY_MISSING` fire for prose-only disclosure); the prose detector was rewritten to require
  an author statement or marker instead of loose keyword co-occurrence.
- **Benchmark**: 143 hand-labelled items in `src/aicontrib/benchmark/corpus.jsonl` (60 commits, 83
  PR descriptions; 68 positives, 75 negatives), `aicontrib benchmark [--corpus PATH] [--kind
  commit|pr-body] [--json] [--fail-on-error]`, scoring precision/recall/F1/accuracy overall, per
  kind and per category with a misclassified list.
- **Audit**: `aicontrib audit [range] [--config PATH] [--mode PRESET] [--limit N] [--json] [--strict]`
  reports AI disclosure adoption, declared-commit compliance, clean rate, findings by code,
  attributions by kind and tool usage.
- Tests: 185 (was 158), including conformance, corpus validation, benchmark metrics and audit
  metrics against a real git repository.

## 0.5.0 - 2026-12-23

- **Agent-native**: new `aicontrib-mcp` console script, a zero-dependency Model Context Protocol
  server over stdio (newline-delimited JSON-RPC 2.0). Tools: `preflight_repository`,
  `lookup_policy`, `compose_disclosure` and `check_disclosure`, each returning text content plus
  structured content.
- **Claude Code plugin** in `integrations/claude-code/aicontrib/` with a `.claude-plugin/plugin.json`
  manifest, `.mcp.json` server config and an `aicontrib-policy` skill; marketplace manifest at
  `.claude-plugin/marketplace.json`.
- **Codex integration** in `integrations/codex/`: `config.toml.example` MCP server block,
  `AGENTS.md` workflow snippet and README.
- **SARIF 2.1.0 output**: `aicontrib check --format sarif` (and `--output PATH`) with one rule per
  finding code, ready for GitHub code scanning.
- **Pull request comment mode**: `aicontrib comment --report report.json` creates or updates one
  marker-tagged comment from a `check --format json --output` report, using the GitHub event
  payload for the PR number.
- Composite action gains `comment` and `sarif` inputs, a `sarif-file` output and a code scanning
  upload step.
- Tests: 158 (was 114), including MCP protocol round trips, a subprocess stdio test, SARIF shape,
  comment upsert logic and integration file validation.

## 0.4.0 - 2026-12-23

- **Policy registry**: 18 curated project policies in `src/aicontrib/registry/*.json` with a JSON
  Schema (`schema.json`), each carrying the source URL, a verbatim quote and a retrieval date.
- New `aicontrib policy` commands: `list`, `show [--json|--toml]`, `export --out .aicontrib.toml`,
  `verify` (re-fetches sources and reports stale quotes; exit 1 when a policy changed) and `schema`.
- New `disclose` preset for projects that require disclosure in text but leave commit trailers
  optional (OpenTelemetry, Caddy, ESLint, Julia, Stan, WordPress). `disclose-in-body` stays for
  projects that forbid AI attribution trailers (Docker, Moby). Preflight classification now tells
  the two apart.
- Tests: 114 (was 71), including registry validation, lookup, TOML round-trips and verification.

## 0.3.1 - 2026-12-23

- Preflight flags more claim phrasings in issue comments ("I'd like to work on this",
  "I have a small fix ready", "May I open a PR?", "I can send a PR") and reporter
  offers to send a patch ("Happy to open one PR", "I can send a PR with tests").

## 0.3.0 - 2026-12-22

- Added `aicontrib preflight <owner/repo> [issue]` with `--json`: a GO/CAUTION/STOP verdict for a
  GitHub repository and issue before you write code. It checks whether pull requests are disabled,
  contributing docs that accept collaborator pull requests only, AI policies mapped to a preset,
  CLA/DCO rules, `AGENTS.md` files, maintainer-approval rules, recent outside merges, and issue
  claims (assignment, claims in comments, open linked pull requests, reporter offering a patch).
- Preflight reads policy from `CONTRIBUTING*`, `AI_POLICY.md`, `AGENTS.md`, `CLAUDE.md` and pull
  request templates, ignoring README prose.

## 0.2.0 - 2026-12-22

- Added a bundled composite GitHub Action (`uses: Adeeb5/aicontrib@v0.2.0`).
- Added `--strict` to treat warnings as errors.
- Added `--pr-body -` to read a PR description from stdin.
- Flag a PR body that declares AI involvement when no commit has the required
  `Assisted-by: Tool:Model` trailer.
- Added CI (Python 3.11-3.13), issue templates and contributing/security docs.
- Removed tracked bytecode caches from the repository.

## 0.1.1 - 2026-12-22

- `check --commit-msg-file` lints a commit message file, so the pre-commit `commit-msg` hook works.


## 0.1.0 - 2026-12-22

- First release.
- `aicontrib check`, `aicontrib init`, `aicontrib presets`.
- Presets: `allow`, `assisted-by-trailer`, `disclose-in-body`, `forbid`.
- Detects `Assisted-by`, `AI-Assisted-By`, `Generated-By` trailers, AI `Co-Authored-By` lines, and
  "Generated with ..." footers in commit messages and PR descriptions.
- JSON output and GitHub Actions annotations.
