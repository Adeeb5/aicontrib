import json
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load(rel):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def test_claude_code_marketplace_points_at_existing_plugin():
    market = _load(".claude-plugin/marketplace.json")
    assert market["name"] == "aicontrib"
    assert market["plugins"][0]["name"] == "aicontrib"
    source = (ROOT / market["plugins"][0]["source"]).resolve()
    assert (source / ".claude-plugin" / "plugin.json").is_file()


def test_claude_code_plugin_manifest_and_mcp_config():
    manifest = _load("integrations/claude-code/aicontrib/.claude-plugin/plugin.json")
    assert manifest["name"] == "aicontrib"
    assert manifest["license"] == "MIT"
    mcp = _load("integrations/claude-code/aicontrib/.mcp.json")
    assert mcp["mcpServers"]["aicontrib"]["command"] == "aicontrib-mcp"


def test_claude_code_skill_has_frontmatter_and_mentions_every_tool():
    text = (ROOT / "integrations/claude-code/aicontrib/skills/aicontrib-policy/SKILL.md").read_text()
    assert text.startswith("---\nname: aicontrib-policy\n")
    assert "description:" in text.split("---", 2)[1]
    for tool in ("preflight_repository", "lookup_policy", "compose_disclosure", "check_disclosure"):
        assert tool in text


def test_codex_config_example_parses_and_matches_mcp_server():
    raw = tomllib.loads((ROOT / "integrations/codex/config.toml.example").read_text(encoding="utf-8"))
    assert raw["mcp_servers"]["aicontrib"]["command"] == "aicontrib-mcp"


def test_codex_agents_snippet_lists_tools():
    text = (ROOT / "integrations/codex/AGENTS.md").read_text()
    for tool in ("preflight_repository", "lookup_policy", "compose_disclosure", "check_disclosure"):
        assert tool in text


def test_action_yaml_has_comment_and_sarif_inputs():
    text = (ROOT / "action.yml").read_text()
    for needle in (
        "comment:",
        "sarif:",
        "sarif-file:",
        "aicontrib comment --report",
        "--format sarif",
        "github/codeql-action/upload-sarif@v3",
    ):
        assert needle in text
