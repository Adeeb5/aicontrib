# aicontrib for Codex

Codex supports stdio MCP servers, so `aicontrib-mcp` plugs straight in.

1. Install aicontrib so `aicontrib-mcp` is on your `PATH`:

   ```sh
   pip install aicontrib
   ```

2. Merge `config.toml.example` into `~/.codex/config.toml` (or a project
   `.codex/config.toml`):

   ```toml
   [mcp_servers.aicontrib]
   command = "aicontrib-mcp"
   args = []
   ```

3. Append the block in `AGENTS.md` to your repository or global `AGENTS.md` so
   Codex calls the tools before writing code and before pushing.

The four tools are `preflight_repository`, `lookup_policy`,
`compose_disclosure` and `check_disclosure`, and behave the same as in the
Claude Code plugin. Verify the server works with:

```sh
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' | aicontrib-mcp
```
