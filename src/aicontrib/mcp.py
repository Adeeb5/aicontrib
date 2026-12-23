"""A stdlib-only Model Context Protocol server for aicontrib.

Run with ``aicontrib-mcp`` (or ``python -m aicontrib.mcp``). Messages are
newline-delimited JSON-RPC 2.0 on stdin/stdout, as the MCP stdio transport
specifies. Agent runtimes such as Claude Code and Codex can then read a
repository's policy, check a draft commit or PR description, and get compliant
disclosure text before anything is pushed.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any, Callable, TextIO

from . import __version__, registry
from .detect import Commit, parse_trailers
from .policy import PRESETS, Policy, check
from .preflight import GitHubClient, format_report, parse_repo, run_preflight

SERVER_NAME = "aicontrib-mcp"
DEFAULT_PROTOCOL_VERSION = "2025-06-18"
SUPPORTED_PROTOCOL_VERSIONS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}
DEFAULT_TOOL = "ClaudeCode"
DEFAULT_MODEL = "claude-sonnet-4-5"

TOOLS: list[dict] = [
    {
        "name": "lookup_policy",
        "description": (
            "Look up a project's published AI contribution policy in the aicontrib registry. "
            "Resolves a project id, name, owner/repo or organization and returns the preset, "
            "the verbatim source quote and a ready-to-use .aicontrib.toml."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Project id, name, owner/repo or organization, e.g. 'mastodon' or 'nextcloud/server'.",
                }
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "compose_disclosure",
        "description": (
            "Compose compliant AI disclosure text for a policy preset: the commit trailer and/or "
            "the pull request body line an agent should add before opening a pull request."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "preset": {
                    "type": "string",
                    "enum": list(PRESETS),
                    "description": "Policy preset from .aicontrib.toml or the registry.",
                },
                "tool": {
                    "type": "string",
                    "description": "Tool name for the Assisted-by trailer (default: ClaudeCode).",
                },
                "model": {
                    "type": "string",
                    "description": "Model name for the Assisted-by trailer (default: claude-sonnet-4-5).",
                },
            },
            "required": ["preset"],
            "additionalProperties": False,
        },
    },
    {
        "name": "check_disclosure",
        "description": (
            "Check a draft commit message, a pull request description, or both against a policy preset. "
            "Returns whether it passes and the exact findings with codes and messages."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "Commit message or PR description to check.",
                },
                "kind": {
                    "type": "string",
                    "enum": ["commit", "pr-body"],
                    "description": "Treat text as a commit message (default) or a pull request description.",
                },
                "pr_body": {
                    "type": "string",
                    "description": "Optional PR description to check alongside a commit message.",
                },
                "preset": {
                    "type": "string",
                    "enum": list(PRESETS),
                    "description": "Policy preset to check against (default: assisted-by-trailer).",
                },
                "strict": {
                    "type": "boolean",
                    "description": "Treat warnings as errors (default: false).",
                },
            },
            "required": ["text"],
            "additionalProperties": False,
        },
    },
    {
        "name": "preflight_repository",
        "description": (
            "Check whether a GitHub repository (and optionally an issue) is worth a pull request "
            "before writing code: pull request limits, AI policy, CLA/DCO, recent outside merges and "
            "whether the issue is already claimed. Returns a GO, CAUTION or STOP verdict. "
            "Set GITHUB_TOKEN in the server environment to raise the GitHub API rate limit."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo": {"type": "string", "description": "Repository as owner/repo or a github.com URL."},
                "issue": {"type": "integer", "description": "Optional issue number to check for claims and linked PRs."},
            },
            "required": ["repo"],
            "additionalProperties": False,
        },
    },
]


class ToolError(Exception):
    """Raised by a tool for user-facing failures (returned with isError true)."""


def _require_str(args: dict, key: str) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ToolError(f"missing or invalid '{key}' (expected a non-empty string)")
    return value


def _policy_from_preset(preset: str) -> Policy:
    if preset not in PRESETS:
        raise ToolError(f"unknown preset {preset!r}; choose from {', '.join(PRESETS)}")
    return Policy.from_mode(preset)


def tool_lookup_policy(args: dict, **_: Any) -> tuple[dict, str]:
    query = _require_str(args, "query")
    entries = registry.load_entries()
    matches = registry.find_entries(entries, query)
    if not matches:
        known = ", ".join(e["id"] for e in entries)
        raise ToolError(f"no policy in the registry matches {query!r}. Known projects: {known}")
    payload = {
        "query": query,
        "matched": len(matches),
        "entries": [
            {
                "id": e["id"],
                "name": e["name"],
                "preset": e["preset"],
                "flags": registry.resolved_flags(e),
                "repos": e.get("repos", []),
                "orgs": e.get("orgs", []),
                "source_url": e.get("source_url"),
                "quote": e.get("quote"),
                "retrieved": e.get("retrieved"),
                "toml": registry.to_toml(e),
            }
            for e in matches
        ],
    }
    text = "\n\n".join(registry.render_entry(e) for e in matches)
    return payload, text


def tool_compose_disclosure(args: dict, **_: Any) -> tuple[dict, str]:
    preset = _require_str(args, "preset")
    policy = _policy_from_preset(preset)
    tool = (args.get("tool") or DEFAULT_TOOL).strip() if isinstance(args.get("tool"), str) else DEFAULT_TOOL
    model = (args.get("model") or DEFAULT_MODEL).strip() if isinstance(args.get("model"), str) else DEFAULT_MODEL
    value = f"{tool}:{model}" if model else tool
    trailer = f"Assisted-by: {value}"
    commit_trailer: str | None = None
    pr_body_line: str | None = None
    notes: list[str] = []
    if policy.forbid_ai:
        notes.append(
            "This project does not accept AI-written contributions; disclosure cannot make an AI-assisted PR compliant."
        )
    elif policy.forbid_attribution_trailers:
        pr_body_line = trailer
        notes.append("Put the disclosure in the pull request description and do NOT add any AI trailer to commits.")
    elif policy.require_assisted_by:
        commit_trailer = trailer
        pr_body_line = trailer
        notes.append("Add the trailer to every commit that used AI help and repeat the line in the pull request description.")
    elif policy.require_body_disclosure:
        pr_body_line = trailer
        notes.append("Add the line to the pull request description; commit trailers are optional.")
    else:
        notes.append("This project does not require AI disclosure; add it anyway if you want to be transparent.")
    payload = {
        "preset": preset,
        "value": value,
        "commit_trailer": commit_trailer,
        "pr_body_line": pr_body_line,
        "notes": notes,
    }
    parts = [f"Preset: {preset}"]
    if commit_trailer:
        parts.append(f"Commit trailer:\n\n    {commit_trailer}")
    if pr_body_line:
        parts.append(f"Pull request body line:\n\n    {pr_body_line}")
    parts.extend(notes)
    return payload, "\n\n".join(parts)


def tool_check_disclosure(args: dict, **_: Any) -> tuple[dict, str]:
    text = _require_str(args, "text")
    kind = args.get("kind") or "commit"
    if kind not in ("commit", "pr-body"):
        raise ToolError("'kind' must be 'commit' or 'pr-body'")
    preset = args.get("preset") or "assisted-by-trailer"
    policy = _policy_from_preset(preset)
    strict = bool(args.get("strict", False))
    pr_body = args.get("pr_body") if isinstance(args.get("pr_body"), str) else None
    if kind == "pr-body":
        if pr_body is not None:
            raise ToolError("for kind='pr-body' pass the description in 'text'")
        commits: list[Commit] = []
        pr_body = text
    else:
        commits = [
            Commit(
                sha="",
                author="",
                committer="",
                subject=text.splitlines()[0] if text.strip() else "",
                body=text,
                trailers=parse_trailers(text),
            )
        ]
    findings = check(commits, policy, pr_body)
    if strict:
        findings = [
            type(f)("error", f.code, f.message, f.sha) if f.level == "warning" else f for f in findings
        ]
    payload = {
        "ok": not any(f.level == "error" for f in findings),
        "mode": policy.mode,
        "kind": kind,
        "findings": [f.as_dict() for f in findings],
    }
    if not findings:
        text_out = f"ok: no findings (mode={policy.mode}, kind={kind})"
    else:
        text_out = "\n".join(f"{f.level}: {f.code}: {f.message}" for f in findings)
    return payload, text_out


def tool_preflight_repository(args: dict, client_factory: Callable[[], Any] | None = None) -> tuple[dict, str]:
    repo_arg = _require_str(args, "repo")
    try:
        repo = parse_repo(repo_arg)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    issue = args.get("issue")
    if issue is not None and not isinstance(issue, int):
        raise ToolError("'issue' must be an integer")
    factory = client_factory or (lambda: GitHubClient(token=os.environ.get("GITHUB_TOKEN") or None))
    try:
        report = run_preflight(factory(), repo, issue)
    except RuntimeError as exc:
        raise ToolError(str(exc)) from exc
    payload = report.as_dict()
    payload["verdict"] = report.verdict
    return payload, format_report(report)


def call_tool(name: str, arguments: dict, **kwargs: Any) -> dict:
    """Run one tool and return an MCP CallToolResult dict."""
    handlers: dict[str, Callable[..., tuple[dict, str]]] = {
        "lookup_policy": tool_lookup_policy,
        "compose_disclosure": tool_compose_disclosure,
        "check_disclosure": tool_check_disclosure,
        "preflight_repository": tool_preflight_repository,
    }
    handler = handlers.get(name)
    if handler is None:
        raise KeyError(name)
    try:
        structured, text = handler(arguments, **kwargs)
    except ToolError as exc:
        return {"content": [{"type": "text", "text": str(exc)}], "isError": True}
    return {
        "content": [{"type": "text", "text": text}],
        "structuredContent": structured,
        "isError": False,
    }


def _error(id_: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": message}}


def _result(id_: Any, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "result": result}


class McpServer:
    """JSON-RPC dispatcher for the aicontrib MCP tools."""

    def __init__(self, *, server_version: str | None = None, **tool_kwargs: Any) -> None:
        self.version = server_version or __version__
        self.tool_kwargs = tool_kwargs

    def _tool_names(self) -> set[str]:
        return {tool["name"] for tool in TOOLS}

    def handle(self, message: Any) -> dict | None:
        if isinstance(message, list):
            responses = [r for r in (self.handle(item) for item in message) if r is not None]
            return responses or None  # type: ignore[return-value]
        if not isinstance(message, dict):
            return _error(None, -32700, "invalid JSON-RPC message")
        method = message.get("method")
        id_ = message.get("id")
        has_id = "id" in message
        if not isinstance(method, str):
            if has_id:
                return _error(id_, -32600, "invalid request: missing method")
            return None
        params = message.get("params") or {}
        if not isinstance(params, dict):
            return _error(id_, -32602, "params must be an object") if has_id else None

        if method == "initialize":
            requested = params.get("protocolVersion")
            version = requested if requested in SUPPORTED_PROTOCOL_VERSIONS else DEFAULT_PROTOCOL_VERSION
            return _result(
                id_,
                {
                    "protocolVersion": version,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": SERVER_NAME, "version": self.version},
                },
            )
        if method == "ping":
            return _result(id_, {}) if has_id else None
        if method == "tools/list":
            return _result(id_, {"tools": TOOLS}) if has_id else None
        if method == "tools/call":
            name = params.get("name")
            arguments = params.get("arguments") or {}
            if not isinstance(name, str):
                return _error(id_, -32602, "missing tool name") if has_id else None
            if name not in self._tool_names():
                return _error(id_, -32602, f"unknown tool {name!r}") if has_id else None
            if not isinstance(arguments, dict):
                return _error(id_, -32602, "tool arguments must be an object") if has_id else None
            try:
                result = call_tool(name, arguments, **self.tool_kwargs)
            except Exception as exc:  # noqa: BLE001 - MCP tool failures become isError results
                result = {"content": [{"type": "text", "text": f"internal error: {exc}"}], "isError": True}
            return _result(id_, result) if has_id else None
        if method.startswith("notifications/"):
            return None
        if not has_id:
            return None
        return _error(id_, -32601, f"method not found: {method}")

    def serve(self, stdin: TextIO, stdout: TextIO) -> None:
        for raw in stdin:
            line = raw.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except ValueError:
                response: Any = _error(None, -32700, "parse error: invalid JSON")
            else:
                response = self.handle(message)
            if response is None:
                continue
            stdout.write(json.dumps(response, separators=(",", ":")) + "\n")
            stdout.flush()


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in ("--version", "-V"):
        print(f"{SERVER_NAME} {__version__}")
        return 0
    if argv and argv[0] in ("--help", "-h"):
        print(
            f"{SERVER_NAME} {__version__}\n\n"
            "MCP server (stdio, newline-delimited JSON-RPC) exposing aicontrib tools:\n"
            + "".join(f"  - {tool['name']}\n" for tool in TOOLS)
        )
        return 0
    server = McpServer()
    try:
        server.serve(sys.stdin, sys.stdout)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
