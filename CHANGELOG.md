# Changelog

## 0.1.0 - 2026-12-22

- First release.
- `aicontrib check`, `aicontrib init`, `aicontrib presets`.
- Presets: `allow`, `assisted-by-trailer`, `disclose-in-body`, `forbid`.
- Detects `Assisted-by`, `AI-Assisted-By`, `Generated-By` trailers, AI `Co-Authored-By` lines, and
  "Generated with ..." footers in commit messages and PR descriptions.
- JSON output and GitHub Actions annotations.
