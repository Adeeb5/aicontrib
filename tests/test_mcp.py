import io
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from aicontrib import __version__  # noqa: E402
from aicontrib.mcp import (  # noqa: E402
    DEFAULT_PROTOCOL_VERSION,
    SERVER_NAME,
    TOOLS,
    McpServer,
    call_tool,
)


def req(method, params=None, id_=1):
    msg = {"jsonrpc": "2.0", "id": id_, "method": method}
    if params is not None:
        msg["params"] = params
    return msg


def call_tool_result(server, name, arguments=None, id_=7):
    out = server.handle(req("tools/call", {"name": name, "arguments": arguments or {}}, id_))
    assert out["id"] == id_
    return out["result"]


# ---------- protocol ----------


def test_initialize_negotiates_protocol_and_names_server():
    server = McpServer()
    out = server.handle(req("initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t"}}))
    result = out["result"]
    assert result["protocolVersion"] == "2025-03-26"
    assert result["serverInfo"] == {"name": SERVER_NAME, "version": __version__}
    assert result["capabilities"]["tools"] == {"listChanged": False}


def test_initialize_falls_back_on_unknown_protocol_version():
    out = McpServer().handle(req("initialize", {"protocolVersion": "1999-01-01"}))
    assert out["result"]["protocolVersion"] == DEFAULT_PROTOCOL_VERSION


def test_notification_gets_no_response():
    server = McpServer()
    assert server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert server.handle({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {}}) is None


def test_ping_and_unknown_method():
    server = McpServer()
    assert server.handle(req("ping")) == {"jsonrpc": "2.0", "id": 1, "result": {}}
    err = server.handle(req("resources/list", id_=2))["error"]
    assert err["code"] == -32601


def test_missing_method_and_bad_params():
    server = McpServer()
    assert server.handle({"jsonrpc": "2.0", "id": 3})["error"]["code"] == -32600
    assert server.handle(req("tools/call", ["not", "an", "object"]))["error"]["code"] == -32602
    assert server.handle(req("tools/call", {"name": "nope"}))["error"]["code"] == -32602


def test_tools_list_exposes_four_schemas():
    out = McpServer().handle(req("tools/list"))
    tools = out["result"]["tools"]
    assert [t["name"] for t in tools] == [
        "lookup_policy",
        "compose_disclosure",
        "check_disclosure",
        "preflight_repository",
    ]
    assert tools == TOOLS
    for tool in tools:
        assert tool["description"]
        assert tool["inputSchema"]["type"] == "object"
        assert tool["inputSchema"]["required"]


def test_serve_reads_newline_delimited_json_and_skips_notifications():
    server = McpServer()
    stdin = io.StringIO(
        "\n".join(
            [
                json.dumps(req("initialize", {"protocolVersion": "2025-06-18"}, 1)),
                json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                json.dumps(req("tools/list", id_=2)),
                "",
            ]
        )
    )
    stdout = io.StringIO()
    server.serve(stdin, stdout)
    lines = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert [line["id"] for line in lines] == [1, 2]


def test_serve_reports_parse_error_and_continues():
    stdin = io.StringIO("not json\n" + json.dumps(req("ping", id_=2)) + "\n")
    stdout = io.StringIO()
    McpServer().serve(stdin, stdout)
    lines = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert lines[0]["error"]["code"] == -32700
    assert lines[1] == {"jsonrpc": "2.0", "id": 2, "result": {}}


def test_subprocess_entry_point_round_trip():
    root = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [sys.executable, "-m", "aicontrib.mcp"],
        input=json.dumps(req("tools/list", id_=1)) + "\n",
        capture_output=True,
        text=True,
        timeout=30,
        cwd=root,
        env={"PYTHONPATH": str(root / "src"), "PATH": "/usr/bin:/bin"},
        check=True,
    )
    out = json.loads(proc.stdout.splitlines()[0])
    assert [t["name"] for t in out["result"]["tools"]][0] == "lookup_policy"


# ---------- tools ----------


def test_lookup_policy_matches_registry_and_returns_toml():
    server = McpServer()
    result = call_tool_result(server, "lookup_policy", {"query": "mastodon"})
    assert not result["isError"]
    entry = result["structuredContent"]["entries"][0]
    assert entry["id"] == "mastodon"
    assert entry["preset"] == "assisted-by-trailer"
    assert 'mode = "assisted-by-trailer"' in entry["toml"]
    assert "mastodon" in result["content"][0]["text"].lower()


def test_lookup_policy_unknown_project_is_tool_error():
    result = call_tool("lookup_policy", {"query": "definitely-not-a-registered-project"})
    assert result["isError"]
    assert "known projects" in result["content"][0]["text"].lower()


def test_lookup_policy_requires_query():
    result = call_tool("lookup_policy", {})
    assert result["isError"]
    assert "query" in result["content"][0]["text"]


def test_compose_disclosure_per_preset():
    server = McpServer()
    trailer = "Assisted-by: Codex:gpt-5.2"
    assisted = call_tool_result(server, "compose_disclosure", {"preset": "assisted-by-trailer", "tool": "Codex", "model": "gpt-5.2"})
    sc = assisted["structuredContent"]
    assert sc["commit_trailer"] == trailer
    assert sc["pr_body_line"] == trailer

    body_only = call_tool_result(server, "compose_disclosure", {"preset": "disclose-in-body", "tool": "Codex", "model": "gpt-5.2"})
    assert body_only["structuredContent"]["commit_trailer"] is None
    assert body_only["structuredContent"]["pr_body_line"] == trailer
    assert "do NOT add" in body_only["content"][0]["text"]

    disclose = call_tool_result(server, "compose_disclosure", {"preset": "disclose", "tool": "Codex", "model": "gpt-5.2"})
    assert disclose["structuredContent"]["commit_trailer"] is None
    assert disclose["structuredContent"]["pr_body_line"] == trailer

    forbidden = call_tool_result(server, "compose_disclosure", {"preset": "forbid", "tool": "Codex", "model": "gpt-5.2"})
    assert forbidden["structuredContent"]["commit_trailer"] is None
    assert forbidden["structuredContent"]["pr_body_line"] is None
    assert "does not accept" in forbidden["content"][0]["text"]

    allow = call_tool_result(server, "compose_disclosure", {"preset": "allow", "tool": "Codex", "model": "gpt-5.2"})
    assert allow["structuredContent"]["commit_trailer"] is None
    assert "does not require" in allow["content"][0]["text"]


def test_compose_disclosure_defaults_and_validation():
    sc = call_tool("compose_disclosure", {"preset": "assisted-by-trailer"})["structuredContent"]
    assert sc["commit_trailer"] == "Assisted-by: ClaudeCode:claude-sonnet-4-5"
    bad = call_tool("compose_disclosure", {"preset": "nonsense"})
    assert bad["isError"]


def test_check_disclosure_accepts_compliant_commit():
    server = McpServer()
    result = call_tool_result(
        server,
        "check_disclosure",
        {"text": "fix: bug\n\nBody.\n\nAssisted-by: ClaudeCode:claude-sonnet-4-5\n", "preset": "assisted-by-trailer"},
    )
    assert not result["isError"]
    assert result["structuredContent"]["ok"] is True
    assert result["structuredContent"]["findings"] == []


def test_check_disclosure_flags_forbidden_and_returns_structured_findings():
    server = McpServer()
    result = call_tool_result(
        server,
        "check_disclosure",
        {"text": "fix: bug\n\nAssisted-by: ClaudeCode:claude-sonnet-4-5\n", "preset": "forbid"},
    )
    sc = result["structuredContent"]
    assert sc["ok"] is False
    assert sc["findings"][0]["code"] == "AI_FORBIDDEN"
    assert "error: AI_FORBIDDEN" in result["content"][0]["text"]


def test_check_disclosure_pr_body_mode_and_missing_disclosure():
    server = McpServer()
    body = call_tool_result(server, "check_disclosure", {"text": "Fixes #1, refactors parser.", "kind": "pr-body", "preset": "disclose"})
    assert body["structuredContent"]["ok"] is True
    commit = call_tool_result(
        server,
        "check_disclosure",
        {
            "text": "fix: parser\n\nAssisted-by: Copilot:gpt-5\n",
            "pr_body": "Fixes #1, refactors parser.",
            "preset": "assisted-by-trailer",
        },
    )
    codes = [f["code"] for f in commit["structuredContent"]["findings"]]
    assert "BODY_DISCLOSURE_MISSING" in codes


def test_check_disclosure_strict_upgrades_warning_on_pr_body():
    server = McpServer()
    args = {"text": "x\n\nAssisted-by: ClaudeCode:claude-sonnet-4-5\n", "pr_body": "Assisted-by: Claude:\n", "preset": "assisted-by-trailer"}
    loose = call_tool_result(server, "check_disclosure", args)["structuredContent"]
    strict = call_tool_result(server, "check_disclosure", dict(args, strict=True))["structuredContent"]
    assert any(f["level"] == "warning" for f in loose["findings"])
    assert all(f["level"] == "error" for f in strict["findings"])
    assert strict["ok"] is False


def test_check_disclosure_rejects_bad_kind_and_missing_text():
    assert call_tool("check_disclosure", {"text": "x", "kind": "diff"}).get("isError")
    assert call_tool("check_disclosure", {}).get("isError")


from aicontrib.preflight import Report  # noqa: E402


def _fake_report():
    return Report(repo="Owner/Repo", issue=5)


def test_preflight_repository_tool_runs_and_reports_verdict(monkeypatch):
    import aicontrib.mcp as mcp

    seen = {}

    def fake_run(client, repo, issue=None):
        seen["repo"] = repo
        seen["issue"] = issue
        return _fake_report()

    monkeypatch.setattr(mcp, "run_preflight", fake_run)
    server = McpServer(client_factory=lambda: object())
    result = call_tool_result(server, "preflight_repository", {"repo": "https://github.com/Owner/Repo", "issue": 5})
    assert not result["isError"]
    assert result["structuredContent"]["verdict"] == "GO"
    assert "GO" in result["content"][0]["text"]
    assert seen == {"repo": "Owner/Repo", "issue": 5}


def test_preflight_repository_tool_returns_error_on_runtime_failure(monkeypatch):
    import aicontrib.mcp as mcp

    def boom(client, repo, issue=None):
        raise RuntimeError("GitHub API returned 403")

    monkeypatch.setattr(mcp, "run_preflight", boom)
    server = McpServer(client_factory=lambda: object())
    result = call_tool_result(server, "preflight_repository", {"repo": "owner/repo"})
    assert result["isError"]
    assert "403" in result["content"][0]["text"]


def test_preflight_repository_tool_validates_arguments():
    assert call_tool("preflight_repository", {"repo": ""}).get("isError")
    result = call_tool("preflight_repository", {"repo": "owner/repo", "issue": "five"})
    assert result.get("isError")
    result = call_tool("preflight_repository", {"repo": "not a repo"})
    assert result.get("isError")
