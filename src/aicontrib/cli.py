"""Command line interface for aicontrib."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import __version__, registry
from . import sarif as sarif_mod
from .audit import cmd_audit
from .benchmark import cmd_benchmark
from .comment import cmd_comment
from .detect import Commit, parse_trailers
from .gitio import default_range, normalize_range, read_commits
from .policy import PRESETS, Finding, Policy, check
from .preflight import GitHubClient, format_report, parse_repo, run_preflight
from .spec import cmd_conformance, cmd_spec


def _pr_body_from_env() -> str | None:
    """In GitHub Actions, read the PR body from the event payload when available."""
    event = os.environ.get("GITHUB_EVENT_PATH")
    if not event or not Path(event).is_file():
        return None
    try:
        data = json.loads(Path(event).read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None
    pr = data.get("pull_request") or {}
    body = pr.get("body")
    return body if isinstance(body, str) else None


def cmd_check(args: argparse.Namespace) -> int:
    try:
        policy = Policy.load(Path(args.config) if args.config else None)
    except (OSError, ValueError) as exc:
        print(f"aicontrib: {exc}", file=sys.stderr)
        return 2
    if args.mode:
        policy = Policy.from_mode(args.mode)

    if args.base:
        range_spec = f"{args.base}..HEAD"
    elif args.range:
        range_spec = args.range
    else:
        range_spec = default_range()
    range_spec = normalize_range(range_spec)

    if args.commit_msg_file:
        try:
            message = Path(args.commit_msg_file).read_text(encoding="utf-8")
        except OSError as exc:
            print(f"aicontrib: {exc}", file=sys.stderr)
            return 2
        # Commit messages being edited may start with comment lines; drop them.
        message = "\n".join(ln for ln in message.splitlines() if not ln.startswith("#"))
        commits = [
            Commit(
                sha="",
                author="",
                committer="",
                subject=message.splitlines()[0] if message.strip() else "",
                body=message,
                trailers=parse_trailers(message),
            )
        ]
        range_spec = f"message:{args.commit_msg_file}"
    else:
        try:
            commits = read_commits(range_spec)
        except RuntimeError as exc:
            print(f"aicontrib: {exc}", file=sys.stderr)
            return 2

    body: str | None = None
    if args.pr_body:
        if args.pr_body == "-":
            body = sys.stdin.read()
        else:
            try:
                body = Path(args.pr_body).read_text(encoding="utf-8")
            except OSError as exc:
                print(f"aicontrib: {exc}", file=sys.stderr)
                return 2
    elif args.pr_body_text is not None:
        body = args.pr_body_text
    elif os.environ.get("GITHUB_ACTIONS") == "true":
        body = _pr_body_from_env()

    findings = check(commits, policy, body)
    if args.strict:
        findings = [
            Finding("error", f.code, f.message, f.sha) if f.level == "warning" else f
            for f in findings
        ]

    report = {
        "ok": not any(f.level == "error" for f in findings),
        "mode": policy.mode,
        "range": range_spec,
        "commits_checked": len(commits),
        "findings": [f.as_dict() for f in findings],
    }
    fmt = "json" if args.json else args.format
    if args.json and args.format == "sarif":
        print("aicontrib: --json and --format sarif are mutually exclusive", file=sys.stderr)
        return 2
    output = None
    if fmt == "json":
        output = json.dumps(report, indent=2)
    elif fmt == "sarif":
        output = sarif_mod.dumps(
            sarif_mod.to_sarif(findings, mode=policy.mode, version=__version__, range_spec=range_spec)
        )
    else:
        gh = os.environ.get("GITHUB_ACTIONS") == "true"
        lines = []
        for f in findings:
            if gh:
                cmd = "error" if f.level == "error" else "warning"
                where = f" commit={f.sha[:12]}" if f.sha else ""
                lines.append(f"::{cmd} title=aicontrib({f.code})::{f.message}{where}")
            else:
                where = f" [{f.sha[:8]}]" if f.sha else ""
                lines.append(f"{f.level}: {f.code}: {f.message}{where}")
        if not findings:
            lines.append(f"aicontrib: ok ({len(commits)} commit(s) checked, mode={policy.mode})")
        else:
            errors = sum(1 for f in findings if f.level == "error")
            warnings = len(findings) - errors
            lines.append(
                f"aicontrib: {errors} error(s), {warnings} warning(s) in {len(commits)} commit(s), mode={policy.mode}"
            )
        output = "\n".join(lines)

    if args.output:
        target = Path(args.output)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(output + "\n", encoding="utf-8")
        if fmt == "text":
            print(output)
    else:
        print(output)
    return 1 if any(f.level == "error" for f in findings) else 0


def cmd_init(args: argparse.Namespace) -> int:
    target = Path(".aicontrib.toml")
    if target.exists() and not args.force:
        print("aicontrib: .aicontrib.toml already exists (use --force to overwrite)", file=sys.stderr)
        return 2
    if args.mode not in PRESETS:
        print(f"aicontrib: unknown mode {args.mode!r}", file=sys.stderr)
        return 2
    p = Policy.from_mode(args.mode)
    lines = [
        "# aicontrib configuration - see https://github.com/Adeeb5/aicontrib",
        f"# preset: {PRESETS[args.mode]['summary']}",
        'mode = "' + p.mode + '"',
        "",
        "# Override preset switches individually if your policy differs:",
        f"# forbid_ai = {str(p.forbid_ai).lower()}",
        f"# forbid_attribution_trailers = {str(p.forbid_attribution_trailers).lower()}",
        f"# require_assisted_by = {str(p.require_assisted_by).lower()}",
        f"# require_body_disclosure = {str(p.require_body_disclosure).lower()}",
        "",
        "# Bot authors to skip entirely:",
        '# ignore_authors = ["dependabot[bot]", "renovate[bot]"]',
        "",
    ]
    target.write_text("\n".join(lines), encoding="utf-8")
    print(f"aicontrib: wrote {target} (mode={args.mode})")
    return 0


def cmd_presets(_args: argparse.Namespace) -> int:
    for name, data in PRESETS.items():
        print(f"{name}\n    {data['summary']}")
    return 0


def cmd_preflight(args: argparse.Namespace) -> int:
    try:
        repo = parse_repo(args.repo)
    except ValueError as exc:
        print(f"aicontrib: {exc}", file=sys.stderr)
        return 2
    try:
        report = run_preflight(GitHubClient(token=args.token), repo, args.issue)
    except RuntimeError as exc:
        print(f"aicontrib: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report.as_dict(), indent=2))
    else:
        print(format_report(report))
    return {"GO": 0, "CAUTION": 1}.get(report.verdict, 2)


def _select_policy_entries(args: argparse.Namespace):
    entries = registry.load_entries()
    queries = list(getattr(args, "queries", None) or [])
    if getattr(args, "query", None):
        queries.append(args.query)
    if not queries:
        return entries, []
    missing = []
    selected = []
    seen = set()
    for query in queries:
        matches = registry.find_entries(entries, query)
        if not matches:
            missing.append(query)
        for entry in matches:
            if entry["id"] not in seen:
                seen.add(entry["id"])
                selected.append(entry)
    return selected, missing


def cmd_policy(args: argparse.Namespace) -> int:
    action = args.policy_command
    if action == "schema":
        print(json.dumps(registry.schema(), indent=2))
        return 0

    entries, missing = _select_policy_entries(args)
    if missing:
        for query in missing:
            print(f"aicontrib: no policy in the registry matches {query!r}", file=sys.stderr)
        return 2

    if action == "list":
        if args.json:
            print(json.dumps(entries, indent=2))
        else:
            for entry in entries:
                targets = ", ".join(entry.get("repos", []) + entry.get("orgs", []))
                print(f"{entry['id']:<18} {entry['preset']:<20} {entry['name']} ({targets})")
        return 0

    if action == "show":
        matches = entries
        if args.json:
            payload = matches[0] if len(matches) == 1 else matches
            print(json.dumps(payload, indent=2))
        elif args.toml:
            print("\n".join(registry.to_toml(e) for e in matches).rstrip() + "\n", end="")
        else:
            print("\n\n".join(registry.render_entry(e) for e in matches))
        return 0

    if action == "export":
        if len(entries) != 1:
            print(
                f"aicontrib: export needs exactly one matching policy, got {len(entries)}",
                file=sys.stderr,
            )
            return 2
        target = Path(args.out)
        if target.exists() and not args.force:
            print(f"aicontrib: {target} already exists (use --force to overwrite)", file=sys.stderr)
            return 2
        target.write_text(registry.to_toml(entries[0]), encoding="utf-8")
        print(f"aicontrib: wrote {target} from registry entry {entries[0]['id']} (mode={entries[0]['preset']})")
        return 0

    if action == "verify":
        results = []
        for entry in entries:
            problems = registry.verify_entry(entry)
            results.append({"id": entry["id"], "ok": not problems, "problems": problems})
        ok = all(r["ok"] for r in results)
        if args.json:
            print(json.dumps({"ok": ok, "checked": len(results), "entries": results}, indent=2))
        else:
            for r in results:
                if r["ok"]:
                    print(f"{r['id']}: ok")
                else:
                    for problem in r["problems"]:
                        print(f"{r['id']}: STALE - {problem}")
            bad = sum(1 for r in results if not r["ok"])
            print(f"aicontrib: {len(results) - bad}/{len(results)} registry entries verified")
        return 0 if ok else 1

    print(f"aicontrib: unknown policy command {action!r}", file=sys.stderr)
    return 2


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="aicontrib",
        description="Lint AI disclosures in commits and pull requests against a project's AI contribution policy.",
    )
    p.add_argument("--version", action="version", version=f"aicontrib {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    c = sub.add_parser("check", help="check commits (and a PR body) against the policy")
    c.add_argument("range", nargs="?", help="git revision range, e.g. origin/main..HEAD")
    c.add_argument("--base", help="base ref; checks BASE..HEAD (same as passing the range)")
    c.add_argument("--pr-body", help="file containing the pull request description (use - for stdin)")
    c.add_argument("--pr-body-text", help="pull request description as a string")
    c.add_argument("--commit-msg-file", help="check a single commit message file (pre-commit commit-msg stage)")
    c.add_argument("--config", help="path to .aicontrib.toml")
    c.add_argument("--mode", choices=list(PRESETS), help="override the configured preset")
    c.add_argument("--json", action="store_true", help="machine readable output (same as --format json)")
    c.add_argument(
        "--format",
        choices=["text", "json", "sarif"],
        default="text",
        help="output format; sarif is SARIF 2.1.0 for GitHub code scanning",
    )
    c.add_argument("--output", metavar="PATH", help="write the report to PATH as well (or instead of stdout for json/sarif)")
    c.add_argument("--strict", action="store_true", help="treat warnings as errors")
    c.set_defaults(func=cmd_check)

    i = sub.add_parser("init", help="write a .aicontrib.toml for this repository")
    i.add_argument("--mode", default="assisted-by-trailer", choices=list(PRESETS))
    i.add_argument("-f", "--force", action="store_true")
    i.set_defaults(func=cmd_init)

    pr = sub.add_parser("presets", help="list available policy presets")
    pr.set_defaults(func=cmd_presets)

    pf = sub.add_parser(
        "preflight",
        help="check whether a repository and issue are worth a pull request before writing code",
    )
    pf.add_argument("repo", help="repository as owner/repo or a github.com URL")
    pf.add_argument("issue", nargs="?", type=int, help="issue number to check for claims and linked PRs")
    pf.add_argument("--token", help="GitHub token (defaults to $GITHUB_TOKEN)")
    pf.add_argument("--json", action="store_true", help="machine readable output")
    pf.set_defaults(func=cmd_preflight)

    pol = sub.add_parser("policy", help="policy registry: list, show, export and verify project policies")
    psub = pol.add_subparsers(dest="policy_command", required=True)

    pl = psub.add_parser("list", help="list registry entries")
    pl.add_argument("--json", action="store_true", help="machine readable output")
    pl.set_defaults(func=cmd_policy)

    ps = psub.add_parser("show", help="show the policy for a project, repository, organization or id")
    ps.add_argument("queries", nargs="+", metavar="query", help="project id, name, owner/repo or organization")
    ps.add_argument("--json", action="store_true", help="machine readable output")
    ps.add_argument("--toml", action="store_true", help="print a ready-to-use .aicontrib.toml")
    ps.set_defaults(func=cmd_policy)

    pe = psub.add_parser("export", help="write .aicontrib.toml for a registry policy")
    pe.add_argument("queries", nargs="+", metavar="query", help="project id, name, owner/repo or organization")
    pe.add_argument("--out", default=".aicontrib.toml", help="output path (default: .aicontrib.toml)")
    pe.add_argument("-f", "--force", action="store_true", help="overwrite an existing file")
    pe.set_defaults(func=cmd_policy)

    pv = psub.add_parser("verify", help="re-fetch policy sources and check each quote is still present")
    pv.add_argument("queries", nargs="*", help="ids, names, repos or orgs to verify (default: all)")
    pv.add_argument("--json", action="store_true", help="machine readable output")
    pv.set_defaults(func=cmd_policy)

    pschema = psub.add_parser("schema", help="print the JSON Schema for registry entries")
    pschema.set_defaults(func=cmd_policy)

    cm = sub.add_parser("comment", help="post or update the aicontrib pull request comment from a check report")
    cm.add_argument("--report", required=True, help="JSON report written by 'aicontrib check --format json --output'")
    cm.add_argument("--pr", type=int, help="pull request number (default: read from the GitHub Actions event or GITHUB_REF)")
    cm.add_argument("--repo", help="owner/repo (default: $GITHUB_REPOSITORY)")
    cm.add_argument("--token", help="GitHub token (default: $GITHUB_TOKEN)")
    cm.set_defaults(func=cmd_comment)

    au = sub.add_parser("audit", help="audit a commit range for AI disclosure adoption and compliance")
    au.add_argument("range", nargs="?", help="git revision range (default: HEAD, the whole history reachable from it)")
    au.add_argument("--config", help="path to .aicontrib.toml")
    au.add_argument("--mode", choices=list(PRESETS), help="override the configured preset")
    au.add_argument("--limit", type=int, help="audit only the newest N commits in the range")
    au.add_argument("--json", action="store_true", help="machine readable output")
    au.add_argument("--strict", action="store_true", help="exit 1 when any error findings are present")
    au.set_defaults(func=cmd_audit)

    bm = sub.add_parser("benchmark", help="score the detector against the labelled benchmark corpus")
    bm.add_argument("--corpus", help="JSONL corpus path (default: bundled corpus)")
    bm.add_argument("--kind", choices=["commit", "pr-body"], help="evaluate only one input kind")
    bm.add_argument("--json", action="store_true", help="machine readable output")
    bm.add_argument("--fail-on-error", action="store_true", help="exit 1 if any item is misclassified")
    bm.set_defaults(func=cmd_benchmark)

    cf = sub.add_parser("conformance", help="run the specification conformance vectors")
    cf.add_argument("--file", help="path to an alternative conformance vector JSON file")
    cf.add_argument("--json", action="store_true", help="machine readable output")
    cf.set_defaults(func=cmd_conformance)

    sp = sub.add_parser("spec", help="show the specification version, presets and check codes")
    sp.add_argument("--json", action="store_true", help="machine readable output")
    sp.set_defaults(func=cmd_spec)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
