# aicontrib for Claude Code

This plugin adds the `aicontrib` MCP server and an `aicontrib-policy` skill so
Claude Code checks a repository's AI contribution policy and issue status before
writing code, and emits compliant disclosure text before pushing.

## Install

From GitHub, inside Claude Code:

```text
/plugin marketplace add Adeeb5/aicontrib
/plugin install aicontrib@aicontrib
```

Or run it from a local checkout:

```text
/plugin marketplace add /path/to/aicontrib
/plugin install aicontrib@aicontrib
```

The plugin starts `aicontrib-mcp`, which must be installed on your `PATH`:

```sh
pip install aicontrib
```

To wire the MCP server in without the plugin:

```sh
claude mcp add aicontrib -- aicontrib-mcp
```

Set `GITHUB_TOKEN` in the environment when you want higher GitHub API rate
limits for `preflight_repository` (it works anonymously at 60 requests/hour).

## What the tools do

| Tool | Purpose |
| --- | --- |
| `preflight_repository` | GO / CAUTION / STOP for a repo and issue before writing code |
| `lookup_policy` | Project policy from the aicontrib registry, with verbatim quote and `.aicontrib.toml` |
| `compose_disclosure` | Commit trailer and PR body line for a preset |
| `check_disclosure` | Lint a draft commit message or PR description |

Everything runs locally over stdio and only contacts GitHub for
`preflight_repository`.
