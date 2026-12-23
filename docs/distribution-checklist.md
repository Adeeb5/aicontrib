# Distribution checklist

Prepared 2026-12-23. None of the listings below have been published: each one is an account action
for `Adeeb5` and needs owner approval. Everything needed from the repository is described here.

## Shipped already

| Channel | Status |
| --- | --- |
| PyPI | [`aicontrib` 1.0.0](https://pypi.org/project/aicontrib/) |
| GitHub release / tag | [`v1.0.0`](https://github.com/Adeeb5/aicontrib/releases/tag/v1.0.0), CI green |
| GitHub Action | Composite action at the repository root (`action.yml`), used as `Adeeb5/aicontrib@v1.0.0` |
| pre-commit hook | `.pre-commit-hooks.yaml`, `rev: v1.0.0` |
| Claude Code plugin | Local marketplace in `.claude-plugin/marketplace.json`, plugin in `integrations/claude-code/aicontrib` |
| Codex integration | `integrations/codex` |
| MCP server | `aicontrib-mcp` over stdio (`aicontrib.mcp`) |

## Blockers at a glance

| Channel | Repository prep | Owner action |
| --- | --- | --- |
| GitHub Marketplace | Ready | Accept agreement, tick Marketplace checkbox on a release |
| Official MCP Registry | 1.0.1 release with `mcp-name` marker; decide package entry point for two console scripts | Install `mcp-publisher`, complete GitHub device login |
| Claude Code directory | Bundle MCP server inside plugin dir; add plugin `LICENSE` | Submit at `claude.ai/directory/manage` |

## 1. GitHub Marketplace (GitHub Action)

The Action root metadata is in place:

| Marketplace requirement | Status |
| --- | --- |
| `action.yml` at repository root | Present |
| `name` | `aicontrib` |
| `description` (max 125 characters) | 94 characters |
| `branding` (`icon` and `color`) | `check-circle`, `purple` |
| Immutable tag and GitHub release | `v1.0.0` |
| Marketplace Developer Agreement | Owner must accept on first publish |

Steps (owner, about 5 minutes):

1. Open the [`v1.0.0` release](https://github.com/Adeeb5/aicontrib/releases/tag/v1.0.0), click **Edit**, tick
   **Publish this Action to the GitHub Marketplace**, choose a primary category (for example
   **Code quality**) and optionally a secondary category, then click **Update release**. If the checkbox
   is unavailable on an existing release, open `action.yml` on GitHub and use the **Draft a release**
   banner to create `v1.0.1`, then tick the checkbox there.
2. Accept the GitHub Marketplace Developer Agreement if prompted. Publishing requires two-factor
   authentication.
3. Confirm the listing opens at `https://github.com/marketplace/actions/aicontrib`, and that a test
   workflow using `uses: Adeeb5/aicontrib@v1.0.0` runs the check.

Future releases: create the GitHub release, tick the Marketplace box, and keep the tag immutable.

## 2. Official MCP Registry

The server already speaks MCP over stdio. Two repository gaps need fixing before publishing:

1. **Ownership marker.** The registry verifies a PyPI package by looking for
   `mcp-name: io.github.Adeeb5/aicontrib` in the package README (which becomes the PyPI description).
   Version 1.0.0 is immutable on PyPI, so add this line to the README (an HTML comment is accepted) and
   publish a new patch release, `1.0.1`, before submitting. Keep the case exact: the GitHub login is
   `Adeeb5`, and the marker must match `server.json` byte-for-byte.

   ```markdown
   <!-- mcp-name: io.github.Adeeb5/aicontrib -->
   ```

2. **Console script ambiguity.** `aicontrib` installs two scripts, `aicontrib` and `aicontrib-mcp`.
   Registry clients commonly run a PyPI server with `uvx <identifier>`, which is ambiguous when a
   package provides more than one executable. Before publishing, either:
   - add a thin `aicontrib-mcp` distribution on PyPI whose single console script is `aicontrib-mcp`
     (depends on `aicontrib` and calls its MCP entry point), or
   - confirm the clients you care about read `runtimeArguments`/can invoke
     `uvx --from aicontrib aicontrib-mcp`, and document that command.

   Smoke-test the chosen command in a clean environment before publishing the registry entry.

Draft `server.json` for the repository root (update `version` with the release):

```json
{
  "$schema": "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json",
  "name": "io.github.Adeeb5/aicontrib",
  "title": "aicontrib",
  "description": "Check a project's AI contribution policy and lint commit and PR disclosures.",
  "repository": {
    "url": "https://github.com/Adeeb5/aicontrib",
    "source": "github"
  },
  "version": "1.0.1",
  "packages": [
    {
      "registryType": "pypi",
      "identifier": "aicontrib",
      "version": "1.0.1",
      "transport": {
        "type": "stdio"
      }
    }
  ]
}
```

The description is 76 characters (the registry limit is 100).

Steps (owner, after the repository prep and release):

```bash
# Install the publisher CLI (macOS/Linux prebuilt binary; brew install mcp-publisher also works)
curl -L "https://github.com/modelcontextprotocol/registry/releases/latest/download/mcp-publisher_$(uname -s | tr '[:upper:]' '[:lower:]')_$(uname -m | sed 's/x86_64/amd64/;s/aarch64/arm64/').tar.gz" | tar xz mcp-publisher

./mcp-publisher validate
./mcp-publisher login github   # opens https://github.com/login/device and asks for a code
./mcp-publisher publish
```

Verify:

```bash
curl "https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.Adeeb5/aicontrib"
```

Do not commit the registry JWT or publish from CI until the entry has been tested manually. For later
releases, bump both `project.version` and `server.json`, validate, and publish the new version.

## 3. Claude Code plugin directory

Third-party plugins are submitted at **https://claude.ai/directory/manage**, not by pull request to
`anthropics/claude-plugins-official` (that repository hosts only Anthropic's own plugins).

Current local plugin: `integrations/claude-code/aicontrib`, listed by the root
`.claude-plugin/marketplace.json`. Before submitting, fix two directory-rule gaps:

1. **Make the plugin self-contained.** The directory requires an MCP server to be launched from a file
   inside the plugin folder, with no dependency download at runtime. Today `.mcp.json` runs
   `aicontrib-mcp` from `PATH`, and the plugin README asks users to `pip install aicontrib`. Bundle a
   self-contained server entry point under the plugin folder and point `.mcp.json` at it using
   `${CLAUDE_PLUGIN_ROOT}`.
2. **Include the license in the plugin folder.** Add a copy of the MIT `LICENSE` inside
   `integrations/claude-code/aicontrib` (the repository root `LICENSE` and `plugin.json` license field
   are present, but the directory checks the plugin folder itself).

Also before submission:

- Update the plugin README to remove the `pip install` requirement once the server is bundled.
- Confirm `README.md` is at least 40 words and that `plugin.json` `version` matches the package
  version (`1.0.0` today; bump with the next release).
- Test from a clean Claude Code session:
  `/plugin marketplace add /path/to/aicontrib` then `/plugin install aicontrib@aicontrib`, and confirm
  the `aicontrib-policy` skill and the four MCP tools load.

Steps (owner): sign in at `https://claude.ai/directory/manage`, connect the GitHub repository and the
`aicontrib` plugin, fill in the directory listing, and submit for review. Directory review is manual;
expect questions about the bundled MCP server and its network use (only `preflight_repository` contacts
GitHub, anonymously unless `GITHUB_TOKEN` is set).

## 4. Other MCP directories (after the official listing)

Once the runtime command is settled and the Official MCP Registry entry is live, submit the same server
metadata to the common third-party directories through their own forms/accounts:

- Smithery (`smithery.ai`)
- Glama (`glama.ai/mcp`)
- PulseMCP (`pulsemcp.com`)
- mcp.so (`mcp.so`)

Use free listings only; do not pay for placement. Link each listing from the README only after it is
live and verified.

## Post-publish verification

- [ ] Marketplace listing `github.com/marketplace/actions/aicontrib` shows `v1.0.0` and the Action runs
      from a fresh workflow.
- [ ] `registry.modelcontextprotocol.io` API returns `io.github.Adeeb5/aicontrib`.
- [ ] The documented MCP launch command starts `aicontrib-mcp` in a clean environment and answers
      `tools/list` (four tools).
- [ ] The plugin installs from the Claude directory in a clean Claude Code session.
- [ ] README links point to live listings only.
