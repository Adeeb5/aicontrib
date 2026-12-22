"""Command line interface for aicontrib."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import __version__
from .detect import Commit, parse_trailers
from .gitio import default_range, normalize_range, read_commits
from .policy import PRESETS, Finding, Policy, check
from .preflight import GitHubClient, format_report, parse_repo, run_preflight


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

    if args.json:
        print(
            json.dumps(
                {
                    "ok": not any(f.level == "error" for f in findings),
                    "mode": policy.mode,
                    "range": range_spec,
                    "commits_checked": len(commits),
                    "findings": [f.as_dict() for f in findings],
                },
                indent=2,
            )
        )
    else:
        gh = os.environ.get("GITHUB_ACTIONS") == "true"
        for f in findings:
            if gh:
                cmd = "error" if f.level == "error" else "warning"
                where = f" commit={f.sha[:12]}" if f.sha else ""
                print(f"::{cmd} title=aicontrib({f.code})::{f.message}{where}")
            else:
                where = f" [{f.sha[:8]}]" if f.sha else ""
                print(f"{f.level}: {f.code}: {f.message}{where}")
        if not findings:
            print(f"aicontrib: ok ({len(commits)} commit(s) checked, mode={policy.mode})")
        else:
            errors = sum(1 for f in findings if f.level == "error")
            warnings = len(findings) - errors
            print(
                f"aicontrib: {errors} error(s), {warnings} warning(s) in {len(commits)} commit(s), mode={policy.mode}"
            )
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
    c.add_argument("--json", action="store_true", help="machine readable output")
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
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
