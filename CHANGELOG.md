# Changelog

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
