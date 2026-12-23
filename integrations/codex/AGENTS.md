<!-- Add this section to the repository or your global AGENTS.md when using Codex with aicontrib. -->

## AI contribution policy (aicontrib)

Before writing code for an open source repository, follow this workflow with the
`aicontrib` MCP tools:

1. Call `preflight_repository` with the target `repo` and `issue`. Do not start
   work on a `STOP` verdict (forbidden AI policy, restricted pull requests, or an
   issue that is already claimed).
2. Call `lookup_policy` for the repository or organization. When it matches, use
   the returned preset and `.aicontrib.toml` rather than guessing.
3. Call `compose_disclosure` for that preset to get the commit trailer and the
   pull request body line. Use the harness and model you actually ran as.
4. Call `check_disclosure` on the draft commit message (`kind: "commit"`) and
   the pull request description (`kind: "pr-body"`). Fix all errors before
   pushing.
5. After committing, verify with `aicontrib check --base origin/main`.

If the project's preset is `forbid`, do not open an AI-assisted pull request.
If it is `disclose-in-body`, keep AI trailers out of commits and disclose in the
PR description only.
