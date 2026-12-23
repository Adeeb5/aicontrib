"""Audit a commit history and report AI disclosure adoption and compliance."""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

from .detect import Commit, find_attributions
from .gitio import read_commits
from .policy import Policy, check


def _is_ignored(commit: Commit, policy: Policy) -> bool:
    return any(pat in commit.author or pat in commit.committer for pat in policy.ignore_authors)


def _tool_name(attr) -> str | None:
    """Extract a stable tool label from an assisted-by or co-author attribution."""
    if attr.kind == "assisted-by":
        return attr.value.split(":", 1)[0].strip() or None
    if attr.kind == "co-author":
        name = attr.value.split("<", 1)[0].strip().strip('"')
        return name or None
    return None


def audit_commits(commits: list[Commit], policy: Policy) -> dict:
    """Compute adoption and compliance metrics for commits under ``policy``.

    Commit-only audit: PR descriptions are not available, so body disclosure checks
    are not evaluated. A commit is "declared" when the detector finds an AI
    attribution (trailer, co-author or footer), "compliant declared" when it is
    declared and produces no error findings under the policy.
    """
    eligible = [c for c in commits if not _is_ignored(c, policy)]
    ignored = len(commits) - len(eligible)

    findings = check(eligible, policy, None)
    by_commit: dict[str, list] = {}
    for f in findings:
        by_commit.setdefault(f.sha or "", []).append(f)

    attributed = 0
    compliant_declared = 0
    clean_commits = 0
    by_code: Counter = Counter()
    by_level: Counter = Counter()
    by_kind: Counter = Counter()
    tools: Counter = Counter()
    violations: list[dict] = []

    for commit in eligible:
        attrs = find_attributions(commit)
        c_findings = by_commit.get(commit.sha, [])
        errors = [f for f in c_findings if f.level == "error"]
        warnings = [f for f in c_findings if f.level != "error"]

        for f in c_findings:
            by_code[f.code] += 1
            by_level[f.level] += 1
        for attr in attrs:
            by_kind[attr.kind] += 1
            tool = _tool_name(attr)
            if tool:
                tools[tool] += 1

        if attrs:
            attributed += 1
            if not errors:
                compliant_declared += 1
        if not errors:
            clean_commits += 1
        if errors:
            violations.append(
                {
                    "sha": commit.sha[:12],
                    "subject": commit.subject[:120],
                    "codes": sorted({f.code for f in errors}),
                }
            )

    total = len(eligible)
    return {
        "total_commits": total,
        "ignored_commits": ignored,
        "ai_declared_commits": attributed,
        "adoption": attributed / total if total else None,
        "compliant_declared_commits": compliant_declared,
        "compliance": compliant_declared / attributed if attributed else None,
        "clean_commits": clean_commits,
        "clean_rate": clean_commits / total if total else None,
        "errors": by_level.get("error", 0),
        "warnings": sum(v for k, v in by_level.items() if k != "error"),
        "by_code": dict(sorted(by_code.items())),
        "by_kind": dict(sorted(by_kind.items())),
        "tools": dict(tools.most_common()),
        "violations": violations,
    }


def run_audit(range_spec: str, policy: Policy, *, cwd: Path | None = None, limit: int | None = None) -> dict:
    """Read commits from git and return the audit report plus range metadata."""
    commits = read_commits(range_spec, cwd=cwd)
    if limit is not None:
        if limit < 1:
            raise ValueError("--limit must be at least 1")
        commits = commits[:limit]
    report = audit_commits(commits, policy)
    return {"mode": policy.mode, "range": range_spec, **report}


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def format_audit(report: dict) -> str:
    lines = [
        f"aicontrib audit: range={report['range']} mode={report['mode']}",
        f"commits: {report['total_commits']} (ignored authors: {report['ignored_commits']})",
        f"AI declared: {report['ai_declared_commits']} ({_pct(report['adoption'])} adoption)",
        f"declared commits passing policy: {report['compliant_declared_commits']}/"
        f"{report['ai_declared_commits']} ({_pct(report['compliance'])} compliance)",
        f"commits with no errors: {report['clean_commits']}/{report['total_commits']} "
        f"({_pct(report['clean_rate'])})",
        f"findings: {report['errors']} error(s), {report['warnings']} warning(s)",
    ]
    if report["by_code"]:
        lines.append("by code: " + ", ".join(f"{code}={count}" for code, count in report["by_code"].items()))
    if report["by_kind"]:
        lines.append("attributions: " + ", ".join(f"{kind}={count}" for kind, count in report["by_kind"].items()))
    if report["tools"]:
        lines.append("tools: " + ", ".join(f"{tool}={count}" for tool, count in report["tools"].items()))
    if report["violations"]:
        lines.append("violations:")
        for v in report["violations"][:20]:
            lines.append(f"  {v['sha']} {v['subject']} [{', '.join(v['codes'])}]")
        if len(report["violations"]) > 20:
            lines.append(f"  ... and {len(report['violations']) - 20} more")
    lines.append(
        "note: commit-only audit; PR descriptions are not inspected, so body disclosure checks are skipped."
    )
    return "\n".join(lines)


def cmd_audit(args) -> int:
    try:
        policy = Policy.load(Path(args.config) if args.config else None)
    except (OSError, ValueError) as exc:
        print(f"aicontrib: {exc}", file=sys.stderr)
        return 2
    if args.mode:
        policy = Policy.from_mode(args.mode)
    range_spec = args.range or "HEAD"
    try:
        report = run_audit(range_spec, policy, limit=args.limit)
    except (RuntimeError, ValueError) as exc:
        print(f"aicontrib: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(format_audit(report))
    if args.strict and report["errors"]:
        return 1
    return 0
