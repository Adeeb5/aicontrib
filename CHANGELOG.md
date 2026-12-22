# Changelog

## 0.1.1 - 2026-12-22

- `check --commit-msg-file` lints a commit message file, so the pre-commit `commit-msg` hook works.


## 0.1.0 - 2026-12-22

- First release.
- `aicontrib check`, `aicontrib init`, `aicontrib presets`.
- Presets: `allow`, `assisted-by-trailer`, `disclose-in-body`, `forbid`.
- Detects `Assisted-by`, `AI-Assisted-By`, `Generated-By` trailers, AI `Co-Authored-By` lines, and
  "Generated with ..." footers in commit messages and PR descriptions.
- JSON output and GitHub Actions annotations.
