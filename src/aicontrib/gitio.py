"""Read commits from git."""

from __future__ import annotations

import subprocess
from pathlib import Path

from .detect import Commit, parse_trailers

SEP = "\x1e"
FIELD = "\x1f"
FORMAT = f"%H{FIELD}%an{FIELD}%cn{FIELD}%B{SEP}"


def _is_shallow_repo(cwd: Path) -> bool:
    r = subprocess.run(
        ["git", "rev-parse", "--is-shallow-repository"], cwd=cwd, capture_output=True, text=True
    )
    return r.returncode == 0 and r.stdout.strip() == "true"


def git(cwd: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout


def read_commits(range_spec: str, cwd: Path | None = None) -> list[Commit]:
    cwd = cwd or Path.cwd()
    out = git(cwd, "log", "--no-merges", f"--format={FORMAT}", range_spec)
    commits: list[Commit] = []
    for record in out.split(SEP):
        record = record.strip("\n")
        if not record:
            continue
        parts = record.split(FIELD)
        if len(parts) < 4:
            continue
        sha, author, committer, message = parts[0], parts[1], parts[2], FIELD.join(parts[3:])
        subject = message.splitlines()[0] if message else ""
        commits.append(
            Commit(
                sha=sha.strip(),
                author=author,
                committer=committer,
                subject=subject,
                body=message,
                trailers=parse_trailers(message),
            )
        )
    return commits


def default_range(cwd: Path | None = None) -> str:
    """Range a CI job or local run should inspect when none is given."""
    cwd = cwd or Path.cwd()
    base = ""
    import os

    base = os.environ.get("AICONTRIB_BASE", "")
    if base:
        return f"{base}..HEAD"
    try:
        git(cwd, "rev-parse", "--verify", "--quiet", "HEAD~1")
        return "HEAD~1..HEAD"
    except RuntimeError:
        return "HEAD"


def normalize_range(spec: str, cwd: Path | None = None) -> str:
    """A bare revision such as ``HEAD`` or ``abc123`` means just that one commit."""
    cwd = cwd or Path.cwd()
    if ".." in spec or "^" in spec or spec.startswith("-"):
        return spec
    try:
        git(cwd, "rev-parse", "--verify", "--quiet", f"{spec}~1")
        return f"{spec}~1..{spec}"
    except RuntimeError:
        return spec
