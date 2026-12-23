---
name: aicontrib-policy
description: Check a GitHub repository's AI contribution policy and issue status before coding, then compose and verify compliant AI disclosure text for commits and pull requests. Use this whenever you are about to contribute AI-assisted work to an open source repository.
---

# aicontrib policy workflow

Use the `aicontrib` MCP tools before writing code and again before pushing.

1. **Preflight** – call `preflight_repository` with the target `repo` and `issue` number. Stop on a `STOP` verdict: the repository is forbidden, pull requests are restricted, or the issue is already claimed. On `CAUTION`, read the checks and follow the project policy.
2. **Policy** – call `lookup_policy` with the repository or organization name. If it matches, use the returned preset and `.aicontrib.toml` instead of guessing.
3. **Compose** – call `compose_disclosure` with the preset (from `.aicontrib.toml`, the registry lookup, or `assisted-by-trailer` when the project has no policy) to get the exact commit trailer and PR body line.
4. **Check** – call `check_disclosure` on the draft commit message (`kind: "commit"`) and on the pull request description (`kind: "pr-body"`). Fix every error before pushing.
5. **Verify locally** – when the repository is checked out, run `aicontrib check --base origin/main` (or `aicontrib check --commit-msg-file .git/COMMIT_EDITMSG`) as a final check.

Rules:

- Never invent a tool or model name in the `Assisted-by:` value; use the harness and model you actually ran as.
- For `disclose-in-body` projects, keep AI trailers out of commits and disclose in the PR description only.
- For `forbid` projects, do not open an AI-assisted pull request; tell the user the project forbids it.
- A `STOP` from `preflight_repository` is final for that issue; suggest another issue rather than working around it.
