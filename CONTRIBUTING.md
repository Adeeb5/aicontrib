# Contributing to aicontrib

Thanks for helping improve `aicontrib`.

## Development

```bash
python -m venv .venv
.venv/bin/pip install -e . pytest
.venv/bin/pytest -q
```

## Pull requests

- Keep changes focused and add a test for behavior changes.
- Update `README.md` and `CHANGELOG.md` when you add a flag, preset or check.
- Include an AI disclosure in the PR description if AI tools helped you. This project follows the
  same rules it checks: say which tool was used and how.
- Do not include generated caches or build artifacts in commits.

## Reporting issues

Include the `aicontrib --version`, the policy mode/config, the command you ran and a minimal commit
message or PR body that reproduces the problem.
