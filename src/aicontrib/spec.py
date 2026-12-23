"""Specification version, conformance runner and spec summary command."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from . import __version__
from .detect import (
    Commit,
    body_discloses_ai,
    find_attributions,
    find_body_attributions,
    parse_trailers,
)
from .policy import PRESETS, Policy, check
from .sarif import RULES

SPEC_VERSION = "1.0"
SPEC_URL = "https://github.com/Adeeb5/aicontrib/blob/main/SPEC.md"
DEFAULT_VECTORS = Path(__file__).with_name("conformance.json")


def make_commit(message: str, author: str = "Dev <dev@example.com>", sha: str = "0" * 40) -> Commit:
    subject = message.splitlines()[0] if message else ""
    return Commit(
        sha=sha,
        author=author,
        committer=author,
        subject=subject,
        body=message,
        trailers=parse_trailers(message),
    )


def load_vectors(path: Path | None = None) -> dict:
    target = Path(path) if path is not None else DEFAULT_VECTORS
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"cannot read conformance vectors from {target}: {exc}") from exc
    if data.get("spec_version") != SPEC_VERSION:
        raise ValueError(
            f"{target}: spec_version {data.get('spec_version')!r} does not match {SPEC_VERSION!r}"
        )
    if not isinstance(data.get("vectors"), list) or not data["vectors"]:
        raise ValueError(f"{target}: vectors must be a non-empty list")
    return data


def run_vector(vector: dict) -> dict:
    """Run one conformance vector and return its id, ok flag and any mismatch."""
    vid = vector.get("id", "<missing id>")
    inp = vector.get("input") or {}
    expect = vector.get("expect") or {}
    messages: list[str]
    if "commits" in inp:
        messages = list(inp["commits"])
    elif "commit" in inp:
        messages = [inp["commit"]]
    else:
        messages = []
    author = inp.get("author", "Dev <dev@example.com>")
    commits = [make_commit(message, author=author) for message in messages]
    pr_body = inp.get("pr_body")

    actual: dict = {}
    checks: list[tuple[str, object, object]] = []
    if "commit_attributions" in expect:
        attrs = []
        for c in commits:
            attrs.extend([a.kind, a.well_formed] for a in find_attributions(c))
        actual["commit_attributions"] = attrs
        checks.append(("commit_attributions", expect["commit_attributions"], attrs))
    if "body_attributions" in expect:
        attrs = [[a.kind, a.well_formed] for a in find_body_attributions(pr_body or "")]
        actual["body_attributions"] = attrs
        checks.append(("body_attributions", expect["body_attributions"], attrs))
    if "discloses" in expect:
        value = body_discloses_ai(pr_body or "")
        actual["discloses"] = value
        checks.append(("discloses", expect["discloses"], value))
    if "findings" in expect:
        policy = Policy.from_mode(inp.get("preset", "assisted-by-trailer"))
        if inp.get("policy"):
            policy.apply_preset(inp["policy"])
        got = sorted([f.level, f.code] for f in check(commits, policy, pr_body))
        want = sorted(list(item) for item in expect["findings"])
        actual["findings"] = got
        checks.append(("findings", want, got))

    failures = []
    for name, want, got in checks:
        if want != got:
            failures.append({"field": name, "expected": want, "actual": got})
    return {"id": vid, "ok": not failures, "failures": failures}


def run_conformance(path: Path | None = None) -> dict:
    data = load_vectors(path)
    results = [run_vector(vector) for vector in data["vectors"]]
    failed = [r for r in results if not r["ok"]]
    return {
        "spec_version": SPEC_VERSION,
        "ok": not failed,
        "total": len(results),
        "passed": len(results) - len(failed),
        "failed": len(failed),
        "results": results,
    }


def format_conformance(report: dict) -> str:
    lines = []
    for result in report["results"]:
        if result["ok"]:
            lines.append(f"{result['id']}: ok")
        else:
            lines.append(f"{result['id']}: FAIL")
            for failure in result["failures"]:
                lines.append(
                    f"  {failure['field']}: expected {failure['expected']!r}, got {failure['actual']!r}"
                )
    lines.append(
        f"aicontrib: spec {report['spec_version']} conformance "
        f"{report['passed']}/{report['total']} vectors passed"
    )
    return "\n".join(lines)


def cmd_conformance(args) -> int:
    try:
        report = run_conformance(Path(args.file) if args.file else None)
    except (OSError, ValueError) as exc:
        print(f"aicontrib: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(format_conformance(report))
    return 0 if report["ok"] else 1


def spec_summary() -> dict:
    return {
        "spec_version": SPEC_VERSION,
        "document": SPEC_URL,
        "implementation": f"aicontrib {__version__}",
        "presets": list(PRESETS),
        "codes": list(RULES),
        "conformance_vectors": len(load_vectors()["vectors"]),
    }


def cmd_spec(args) -> int:
    try:
        summary = spec_summary()
    except (OSError, ValueError) as exc:
        print(f"aicontrib: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(summary, indent=2))
        return 0
    print(f"aicontrib specification {summary['spec_version']}")
    print(summary["document"])
    print("presets: " + ", ".join(summary["presets"]))
    print("check codes: " + ", ".join(summary["codes"]))
    print(f"conformance vectors: {summary['conformance_vectors']}")
    return 0
