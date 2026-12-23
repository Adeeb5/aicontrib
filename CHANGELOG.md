# Changelog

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
