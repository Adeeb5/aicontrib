"""Render and upsert a pull request comment from an ``aicontrib check --json`` report."""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.github.com"
MARKER = "<!-- aicontrib-report -->"
USER_AGENT = "aicontrib"
TITLE = "aicontrib AI disclosure check"


def render_comment(report: dict) -> str:
    """Turn the JSON emitted by ``aicontrib check --json`` into a Markdown comment."""
    findings = report.get("findings") or []
    mode = report.get("mode", "")
    checked = report.get("commits_checked", 0)
    lines = [MARKER, f"### {TITLE}", ""]
    if findings:
        errors = sum(1 for f in findings if f.get("level") == "error")
        warnings = len(findings) - errors
        lines.append(
            f"**{errors} error(s), {warnings} warning(s)** in {checked} commit(s) checked (mode `{mode}`)."
        )
        lines.append("")
        lines.append("| Level | Code | Commit | Message |")
        lines.append("| --- | --- | --- | --- |")
        for f in findings:
            sha = f.get("commit") or ""
            short = f"`{sha[:8]}`" if sha else "-"
            level = f.get("level", "")
            message = str(f.get("message", "")).replace("|", "\\|")
            lines.append(f"| {level} | `{f.get('code', '')}` | {short} | {message} |")
        lines.append("")
        lines.append(
            "Fix the items above, then push again. See the [checks table](https://github.com/Adeeb5/aicontrib#checks)."
        )
    else:
        lines.append(f"No findings in {checked} commit(s) checked (mode `{mode}`).")
    return "\n".join(lines) + "\n"


def _request(method: str, url: str, token: str, payload: dict | None = None, timeout: float = 20.0):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        url,
        method=method,
        data=data,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": USER_AGENT,
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        return resp.status, json.loads(raw) if raw else {}


def upsert_comment(
    repo: str,
    number: int,
    body: str,
    token: str,
    *,
    api: str = API,
    request=None,
    timeout: float = 20.0,
) -> tuple[str, int]:
    """Create the aicontrib comment on a PR, or update the existing one.

    Returns ``("updated"|"created", comment_id)``.
    """
    if request is None:
        request = _request
    if not token:
        raise RuntimeError("GITHUB_TOKEN is required to comment on a pull request")
    url = f"{api}/repos/{repo}/issues/{number}/comments?per_page=100"
    status, existing = request("GET", url, token, timeout=timeout)
    if status != 200:
        raise RuntimeError(f"GitHub API returned {status} while listing comments")
    for comment in existing:
        if isinstance(comment.get("body"), str) and MARKER in comment["body"]:
            cid = comment["id"]
            status, _ = request(
                "PATCH",
                f"{api}/repos/{repo}/issues/comments/{cid}",
                token,
                {"body": body},
                timeout=timeout,
            )
            if status not in (200, 201):
                raise RuntimeError(f"GitHub API returned {status} while updating comment {cid}")
            return "updated", cid
    status, created = request(
        "POST",
        f"{api}/repos/{repo}/issues/{number}/comments",
        token,
        {"body": body},
        timeout=timeout,
    )
    if status not in (200, 201):
        raise RuntimeError(f"GitHub API returned {status} while creating the comment")
    return "created", created.get("id", 0)


def _pr_number_from_env() -> int | None:
    event = os.environ.get("GITHUB_EVENT_PATH")
    if event and Path(event).is_file():
        try:
            data = json.loads(Path(event).read_text(encoding="utf-8"))
            pr = data.get("pull_request") or {}
            num = pr.get("number") or (data.get("issue") or {}).get("number")
            if isinstance(num, int):
                return num
        except (ValueError, OSError):
            pass
    ref = os.environ.get("GITHUB_REF", "")
    if ref.startswith("refs/pull/"):
        parts = ref.split("/")
        if len(parts) > 2 and parts[2].isdigit():
            return int(parts[2])
    return None


def cmd_comment(args, parser=None) -> int:
    """Entry used by the CLI `comment` subcommand."""
    report_path = Path(args.report)
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"aicontrib: cannot read report {report_path}: {exc}", file=sys.stderr)
        return 2
    repo = args.repo or os.environ.get("GITHUB_REPOSITORY", "")
    number = args.pr or _pr_number_from_env()
    token = args.token or os.environ.get("GITHUB_TOKEN", "")
    if not repo or not number:
        print(
            "aicontrib: comment needs a pull request number (--pr or the GitHub Actions event payload)",
            file=sys.stderr,
        )
        return 2
    body = render_comment(report)
    try:
        action, cid = upsert_comment(repo, number, body, token)
    except (RuntimeError, urllib.error.URLError, OSError) as exc:
        print(f"aicontrib: {exc}", file=sys.stderr)
        return 2
    print(f"aicontrib: {action} PR comment on {repo}#{number} (id {cid})")
    return 0
