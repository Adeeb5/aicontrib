"""Preflight: decide whether a repository and issue are worth a pull request.

The checks encode the dead ends that cost the most time when contributing to other
people's projects: repositories that do not take outside pull requests, issues that
somebody already claimed, forbidden AI policies and required CLAs.

Network access goes through a small client object so tests can supply a fake.
"""

from __future__ import annotations

import base64
import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from .policy import PRESETS

API = "https://api.github.com"

GO = "GO"
CAUTION = "CAUTION"
STOP = "STOP"

POLICY_FILE_NAMES = (
    "contributing.md",
    "contributing.rst",
    "contributing.txt",
    "agents.md",
    "claude.md",
    "ai_policy.md",
    "ai-policy.md",
    "pull_request_template.md",
    "readme.md",
)

CLA_PATTERNS = (
    r"contributor license agreement",
    r"\bcla\b",
    r"cla-assistant",
    r"individual contributor license",
)
DCO_PATTERNS = (r"developer certificate of origin", r"signed-off-by", r"\bdco\b", r"git commit -s")

COLLABORATOR_ONLY_PATTERNS = (
    r"limited to[^.\n]{0,40}collaborators",
    r"collaborators only",
    r"(?:does not|do not|don't|doesn't|not) accept (?:pull requests|prs|contributions) from",
    r"only (?:accept|accepts) (?:pull requests|prs) from (?:maintainers|collaborators|members)",
    r"not (?:currently )?accepting (?:external|outside) (?:pull requests|prs|contributions)",
)

CLA_NEGATIONS = (
    r"\b(?:do not|don't|does not|doesn't|not|no|without)\b.*\bcla\b",
    r"\bno (?:formal )?(?:cla|contributor license agreement)",
)

AI_FORBID_PATTERNS = (
    r"(?:ai|llm)[- ](?:generated|written|assisted)[^.\n]{0,80}(?:not accepted|will be rejected|are rejected|not allowed|prohibited|banned|forbidden|will not be accepted)",
    r"\bno (?:llm|ai) bots\b",
    r"\bno (?:unsupervised )?(?:agentic|ai|llm)[- ](?:tools|agents|bots)\b",
    r"(?:we|project|maintainers) (?:do not|don't|will not|won't|never) (?:accept|allow|merge)[^.\n]{0,60}(?:ai|llm)[- ](?:generated|written|assisted)",
    r"no (?:ai|llm)[- ]generated (?:code|contributions|content)",
    r"(?:ai|llm)[- ](?:generated|written)[^.\n]{0,40}(?:contributions|code|pull requests)[^.\n]{0,40}(?:are|is) (?:not permitted|not welcome|prohibited)",
)
AI_DISCLOSE_PATTERNS = (
    r"assisted-by",
    r"disclose[^.\n]{0,60}\b(?:ai|llm|agent|tool)",
    r"\b(?:ai|llm)[^.\n]{0,60}must be disclosed",
    r"ai disclosure",
    r"\b(?:state|declare|mention)\b[^.\n]{0,40}\b(?:ai|llm)\b",
    r"\b(?:ai|llm|agent)[^.\n]{0,80}disclos",
)
AI_TRAILER_FORBID_PATTERNS = (
    r"skip the ai attribution trailer",
    r"no (?:ai )?attribution trailer",
    r"(?:do not|don't|must not|should not) (?:add|include|use)[^.\n]{0,60}(?:assisted-by|co-authored-by)[^.\n]{0,40}(?:trailer|tool)",
    r"disclosure belongs in the [^.\n]{0,30}description, not (?:in )?the commit",
)
AI_TERMS_PATTERNS = (
    r"\bgenerative ai\b",
    r"\b(?:llm|ai)[- ](?:generated|assisted|based)\b",
    r"\b(?:ai|llm)[- ]policy\b",
    r"\b(?:llm|ai) bots?\b",
)

AI_WELCOME_PATTERNS = (
    r"(?:ai|agent|llm)[- ]?(?:assisted )?contributions? (?:are|is) welcome",
    r"agent contributions are welcome",
    r"welcome[^.\n]{0,40}(?:ai|agent)[- ]assisted",
)
MAINTAINER_APPROVAL_PATTERNS = (
    r"explicitly asked (?:me|you) to open",
    r"maintainer[^.\n]{0,60}(?:approve|approval|assign)[^.\n]{0,60}before",
    r"wait (?:for|until)[^.\n]{0,40}(?:assigned|approved|assignment)",
    r"(?:ask|get)[^.\n]{0,30}(?:assigned|assignment)[^.\n]{0,40}before",
    r"/approve",
)

CLAIM_COMMENT_PATTERNS = (
    r"\bi(?:'ll| will) (?:take|work on|fix|handle|submit|open)",
    r"\bi(?:'m| am) (?:working on|on it|taking|going to (?:fix|work))",
    r"\bworking on (?:this|a fix|it)\b",
    r"\bcan i (?:work on|take|pick|be assigned)",
    r"\bassign (?:this )?to me\b",
    r"\bplease assign\b",
    r"\bopened (?:a )?(?:pr|pull request)\b",
    r"\bpr (?:is )?(?:up|open|ready)\b",
    r"\b(?:i )?can (?:send|open|submit|provide|file|cover)\b[^.\n]{0,40}\b(?:pr|pull request|patch)\b",
    r"\bmay i (?:open|send|submit|file)\b",
    r"\b(?:i(?:'m| am) )?(?:already )?working on (?:the|a) (?:fix|pr|pull request)\b",
    r"\bi(?:'d| would) like to (?:work on|take|fix|handle|pick)\b",
    r"\bi have a (?:small |working )?(?:fix|change|patch) ready\b",
)

OUTSIDE_ASSOCIATIONS = {"NONE", "FIRST_TIMER", "FIRST_TIME_CONTRIBUTOR", "CONTRIBUTOR"}


@dataclass
class Check:
    level: str  # "stop", "caution", "info"
    code: str
    message: str

    def as_dict(self) -> dict:
        return {"level": self.level, "code": self.code, "message": self.message}


@dataclass
class Report:
    repo: str
    issue: int | None = None
    checks: list[Check] = field(default_factory=list)
    suggested_mode: str | None = None
    facts: dict = field(default_factory=dict)

    def add(self, level: str, code: str, message: str) -> None:
        self.checks.append(Check(level, code, message))

    @property
    def verdict(self) -> str:
        if any(c.level == "stop" for c in self.checks):
            return STOP
        if any(c.level == "caution" for c in self.checks):
            return CAUTION
        return GO

    def as_dict(self) -> dict:
        return {
            "repo": self.repo,
            "issue": self.issue,
            "verdict": self.verdict,
            "suggested_mode": self.suggested_mode,
            "facts": self.facts,
            "checks": [c.as_dict() for c in self.checks],
        }


class GitHubClient:
    """Minimal GitHub REST client built on the standard library."""

    def __init__(self, token: str | None = None, base: str = API, timeout: float = 20.0):
        self.token = token if token is not None else os.environ.get("GITHUB_TOKEN")
        self.base = base
        self.timeout = timeout

    def get(self, path: str):
        """Return decoded JSON, or None when the resource does not exist."""
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "aicontrib-preflight",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(self.base + path, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            if exc.code in (403, 429):
                raise RuntimeError(
                    "GitHub API rate limit or access denied (set GITHUB_TOKEN to raise the limit)"
                ) from exc
            raise RuntimeError(f"GitHub API error {exc.code} for {path}") from exc
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            raise RuntimeError(f"could not reach GitHub: {exc}") from exc


def _matches(text: str, patterns: tuple[str, ...]) -> list[str]:
    """Return the distinct source lines of text that match any pattern."""
    hits: list[str] = []
    compiled = [re.compile(p, re.IGNORECASE) for p in patterns]
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and any(rx.search(stripped) for rx in compiled):
            snippet = stripped[:160]
            if snippet not in hits:
                hits.append(snippet)
    return hits


def classify_ai_policy(text: str) -> tuple[str | None, list[str]]:
    """Map contributing text to an aicontrib preset, with the lines that justify it.

    Returns (None, []) when nothing in the text speaks about AI. The result is a
    suggestion: the evidence lines are what a human should read.
    """
    forbid = _matches(text, AI_FORBID_PATTERNS)
    if forbid:
        return "forbid", forbid
    disclose = _matches(text, AI_DISCLOSE_PATTERNS)
    if disclose:
        if _matches(text, AI_TRAILER_FORBID_PATTERNS):
            return "disclose-in-body", disclose
        if any(re.search(r"assisted-by", line, re.IGNORECASE) for line in disclose):
            return "assisted-by-trailer", disclose
        return "disclose", disclose
    welcome = _matches(text, AI_WELCOME_PATTERNS)
    if welcome:
        return "allow", welcome
    terms = _matches(text, AI_TERMS_PATTERNS)
    if terms:
        return "review", terms
    return None, []


def _decode_file(payload) -> str | None:
    if not isinstance(payload, dict) or payload.get("encoding") != "base64":
        return None
    try:
        return base64.b64decode(payload.get("content", "")).decode("utf-8", errors="replace")
    except ValueError:
        return None


def _policy_paths(client, repo: str) -> list[str]:
    paths: list[str] = []
    for directory in ("", ".github", "docs"):
        listing = client.get(f"/repos/{repo}/contents/{directory}".rstrip("/"))
        if not isinstance(listing, list):
            continue
        for entry in listing:
            name = str(entry.get("name", ""))
            if entry.get("type") == "file" and name.lower() in POLICY_FILE_NAMES:
                paths.append(str(entry.get("path", name)))
    return paths


def check_repository(client, report: Report) -> dict | None:
    meta = client.get(f"/repos/{report.repo}")
    if meta is None:
        report.add("stop", "REPO_NOT_FOUND", f"{report.repo} does not exist or is private.")
        return None
    report.facts["default_branch"] = meta.get("default_branch")
    report.facts["stars"] = meta.get("stargazers_count")
    report.facts["pushed_at"] = meta.get("pushed_at")
    if meta.get("archived"):
        report.add("stop", "ARCHIVED", "The repository is archived and read-only.")
    if meta.get("disabled"):
        report.add("stop", "DISABLED", "The repository is disabled.")
    if meta.get("has_pull_requests") is False:
        report.add("stop", "PULL_REQUESTS_DISABLED", "Pull requests are disabled on this repository.")
    return meta


def check_outside_merges(client, report: Report, sample: int = 30) -> None:
    pulls = client.get(f"/repos/{report.repo}/pulls?state=closed&per_page={sample}&sort=updated&direction=desc")
    if not isinstance(pulls, list):
        return
    merged = [p for p in pulls if p.get("merged_at")]
    outside = [p for p in merged if p.get("author_association") in OUTSIDE_ASSOCIATIONS]
    report.facts["recent_merged"] = len(merged)
    report.facts["recent_outside_merged"] = len(outside)
    if not merged:
        report.add("caution", "NO_RECENT_MERGES", f"None of the last {len(pulls)} closed pull requests was merged.")
    elif not outside:
        report.add(
            "caution",
            "NO_OUTSIDE_MERGES",
            f"{len(merged)} recent merged pull requests, none by an outside contributor.",
        )
    else:
        report.add("info", "OUTSIDE_MERGES", f"{len(outside)} of {len(merged)} recent merged pull requests came from outside contributors.")


def check_policy_files(client, report: Report) -> None:
    paths = _policy_paths(client, report.repo)
    report.facts["policy_files"] = paths
    if not paths:
        report.add("info", "NO_CONTRIBUTING", "No CONTRIBUTING, AGENTS.md or PR template found.")
        return
    combined: dict[str, str] = {}
    for path in paths:
        text = _decode_file(client.get(f"/repos/{report.repo}/contents/{path}"))
        if text:
            combined[path] = text
    # README files are marketing pages; their prose produces noise, so policy
    # rules are read from CONTRIBUTING, AGENTS.md, AI_POLICY and PR templates.
    policy_text = "\n".join(
        text for path, text in combined.items() if Path(path).name.lower() != "readme.md"
    )
    blob = policy_text

    only = _matches(blob, COLLABORATOR_ONLY_PATTERNS)
    if only:
        report.add("stop", "COLLABORATORS_ONLY", "Outside pull requests are not accepted: " + only[0])

    mode, evidence = classify_ai_policy(blob)
    report.suggested_mode = mode if mode in PRESETS else None
    if mode == "forbid":
        report.add("stop", "AI_FORBIDDEN", "The project forbids AI-written contributions: " + evidence[0])
    elif mode in ("assisted-by-trailer", "disclose", "disclose-in-body"):
        report.add("caution", "AI_DISCLOSURE_REQUIRED", f"AI disclosure rules found (preset {mode}): " + evidence[0])
    elif mode == "allow":
        report.add("info", "AI_WELCOME", "AI-assisted contributions are welcome: " + evidence[0])
    elif mode == "review":
        report.add("caution", "AI_POLICY_UNSPECIFIED", "The project has AI-related contribution rules; read them: " + evidence[0])

    approval = _matches(blob, MAINTAINER_APPROVAL_PATTERNS)
    if approval:
        report.add("caution", "MAINTAINER_APPROVAL", "A maintainer must approve or assign first: " + approval[0])

    cla = [
        line for line in _matches(blob, CLA_PATTERNS) if not _matches(line, CLA_NEGATIONS)
    ]
    if cla:
        report.add("caution", "CLA", "A contributor license agreement is mentioned: " + cla[0])
    elif _matches(blob, DCO_PATTERNS):
        report.add("info", "DCO", "Commits need a Signed-off-by line (DCO): use git commit -s.")
    if any(p.lower().endswith(("agents.md", "claude.md")) for p in paths):
        report.add("info", "AGENT_FILE", "The repository has an agent instruction file; read it before coding.")


def check_issue(client, report: Report) -> None:
    number = report.issue
    issue = client.get(f"/repos/{report.repo}/issues/{number}")
    if issue is None:
        report.add("stop", "ISSUE_NOT_FOUND", f"Issue #{number} does not exist.")
        return
    if "pull_request" in issue:
        report.add("stop", "NOT_AN_ISSUE", f"#{number} is a pull request, not an issue.")
        return
    if issue.get("state") != "open":
        report.add("stop", "ISSUE_CLOSED", f"Issue #{number} is closed.")
    assignees = [a.get("login") for a in issue.get("assignees") or []]
    if assignees:
        report.add("stop", "ASSIGNED", "The issue is assigned to " + ", ".join(assignees) + ".")
    if issue.get("locked"):
        report.add("caution", "LOCKED", "The issue is locked.")

    timeline = client.get(f"/repos/{report.repo}/issues/{number}/timeline?per_page=100") or []
    linked: list[str] = []
    for event in timeline:
        if event.get("event") != "cross-referenced":
            continue
        source = (event.get("source") or {}).get("issue") or {}
        if "pull_request" not in source:
            continue
        if source.get("state") == "open":
            linked.append(f"#{source.get('number')}")
    if linked:
        report.add("stop", "OPEN_PR_LINKED", "An open pull request already references this issue: " + ", ".join(linked) + ".")

    comments = client.get(f"/repos/{report.repo}/issues/{number}/comments?per_page=100") or []
    author = (issue.get("user") or {}).get("login")
    claimers = []
    rx = [re.compile(p, re.IGNORECASE) for p in CLAIM_COMMENT_PATTERNS]
    for comment in comments:
        user = (comment.get("user") or {}).get("login")
        if user and (comment.get("user") or {}).get("type") == "Bot":
            continue
        if any(r.search(comment.get("body") or "") for r in rx):
            claimers.append(user)
    if claimers:
        report.add("caution", "CLAIM_COMMENT", "A comment looks like a claim by " + ", ".join(sorted(set(filter(None, claimers)))) + "; read it before starting.")
    offers = re.compile(
        r"\b(?:i(?:'ll| will)|i can|i could|i'd be happy to|happy to|can)\s+"
        r"(?:send|open|submit|provide|file|cover)\b[^.\n]{0,30}\b(?:pr|pull request|patch)\b"
        r"|\bmay i\s+(?:open|send|submit|file)\b[^.\n]{0,30}\b(?:pr|pull request|patch)\b",
        re.IGNORECASE,
    )
    if author and offers.search(issue.get("body") or ""):
        report.add("caution", "REPORTER_OFFERS_PATCH", f"The reporter @{author} offered to send a patch.")
    report.facts["issue_comments"] = len(comments)


def run_preflight(client, repo: str, issue: int | None = None) -> Report:
    report = Report(repo=repo, issue=issue)
    meta = check_repository(client, report)
    if meta is None:
        return report
    check_policy_files(client, report)
    check_outside_merges(client, report)
    if issue is not None:
        check_issue(client, report)
    return report


def parse_repo(value: str) -> str:
    """Accept owner/repo or a github.com URL and return owner/repo."""
    value = value.strip()
    match = re.match(r"^(?:https?://github\.com/)?([\w.-]+)/([\w.-]+?)(?:\.git)?(?:/.*)?$", value)
    if not match:
        raise ValueError(f"not a GitHub repository: {value!r} (use owner/repo)")
    return f"{match.group(1)}/{match.group(2)}"


def format_report(report: Report) -> str:
    lines = [f"preflight {report.repo}" + (f" issue #{report.issue}" if report.issue else "")]
    order = {"stop": 0, "caution": 1, "info": 2}
    for c in sorted(report.checks, key=lambda c: order[c.level]):
        lines.append(f"  {c.level:<7} {c.code}: {c.message}")
    if report.suggested_mode:
        lines.append(f"  suggested aicontrib mode: {report.suggested_mode}")
    lines.append(f"verdict: {report.verdict}")
    return "\n".join(lines)
