"""Policy presets, configuration loading and the lint engine."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .detect import Attribution, Commit, body_discloses_ai, find_attributions, find_body_attributions

PRESETS: dict[str, dict] = {
    "allow": {
        "summary": "No AI restrictions (e.g. Valkey, Debian GR 2026).",
        "forbid_ai": False,
        "forbid_attribution_trailers": False,
        "require_assisted_by": False,
        "require_body_disclosure": False,
    },
    "assisted-by-trailer": {
        "summary": "AI help allowed; commits must carry an 'Assisted-by: Tool:Model' trailer and the PR body must disclose AI use (e.g. Mastodon, Nextcloud, Nixpkgs, Stan, Elixir).",
        "forbid_ai": False,
        "forbid_attribution_trailers": False,
        "require_assisted_by": True,
        "require_body_disclosure": True,
    },
    "disclose": {
        "summary": "AI help allowed; disclosure goes in the PR description or PR/issue text, commit trailers are optional (e.g. OpenTelemetry, Caddy, ESLint, Julia, WordPress).",
        "forbid_ai": False,
        "forbid_attribution_trailers": False,
        "require_assisted_by": False,
        "require_body_disclosure": True,
    },
    "disclose-in-body": {
        "summary": "AI help allowed; disclosure goes in the PR description and commit trailers must not attribute the tool (e.g. Docker, Moby).",
        "forbid_ai": False,
        "forbid_attribution_trailers": True,
        "require_assisted_by": False,
        "require_body_disclosure": True,
    },
    "forbid": {
        "summary": "AI-written contributions are not accepted (e.g. Syncthing, DNSCrypt doh-server, Pallets).",
        "forbid_ai": True,
        "forbid_attribution_trailers": False,
        "require_assisted_by": False,
        "require_body_disclosure": False,
    },
}

CONFIG_SECTION = "aicontrib"


@dataclass
class Policy:
    mode: str = "assisted-by-trailer"
    forbid_ai: bool = False
    forbid_attribution_trailers: bool = False
    require_assisted_by: bool = False
    require_body_disclosure: bool = True
    ignore_authors: list[str] = field(default_factory=list)

    @classmethod
    def from_mode(cls, mode: str) -> "Policy":
        if mode not in PRESETS:
            raise ValueError(f"unknown mode {mode!r}; choose from {', '.join(PRESETS)}")
        p = cls(mode=mode)
        p.apply_preset(PRESETS[mode])
        return p

    def apply_preset(self, data: dict) -> None:
        for k in (
            "forbid_ai",
            "forbid_attribution_trailers",
            "require_assisted_by",
            "require_body_disclosure",
        ):
            if k in data:
                setattr(self, k, bool(data[k]))
        if "ignore_authors" in data:
            self.ignore_authors = list(data["ignore_authors"])

    @classmethod
    def load(cls, path: Path | None = None) -> "Policy":
        if path is not None:
            raw = tomllib.loads(path.read_text(encoding="utf-8"))
            data = raw.get(CONFIG_SECTION, raw)
        else:
            found = _discover()
            if found is None:
                return cls.from_mode("assisted-by-trailer")
            data = found
        mode = data.get("mode", "assisted-by-trailer")
        p = cls.from_mode(mode)
        p.apply_preset(data)
        return p


def _discover() -> dict | None:
    """Look for .aicontrib.toml, or [tool.aicontrib] in pyproject.toml, near cwd."""
    cwd = Path.cwd()
    for parent in [cwd, *cwd.parents]:
        f = parent / ".aicontrib.toml"
        if f.is_file():
            raw = tomllib.loads(f.read_text(encoding="utf-8"))
            return raw.get(CONFIG_SECTION, raw)
        py = parent / "pyproject.toml"
        if py.is_file():
            raw = tomllib.loads(py.read_text(encoding="utf-8"))
            sec = raw.get("tool", {}).get(CONFIG_SECTION)
            if isinstance(sec, dict):
                return sec
        if (parent / ".git").exists():
            break
    return None


@dataclass
class Finding:
    level: str  # "error" or "warning"
    code: str
    message: str
    sha: str = ""

    def as_dict(self) -> dict:
        return {"level": self.level, "code": self.code, "message": self.message, "commit": self.sha or None}


def check(commits: list[Commit], policy: Policy, pr_body: str | None = None) -> list[Finding]:
    """Lint commits (and optionally a PR description) against ``policy``."""
    findings: list[Finding] = []
    body_attrs = find_body_attributions(pr_body or "")
    body_discloses = body_discloses_ai(pr_body or "")
    ai_declared = False
    assisted_seen = False

    for c in commits:
        if any(pat in c.author or pat in c.committer for pat in policy.ignore_authors):
            continue
        attrs = find_attributions(c)
        ai_declared = ai_declared or bool(attrs)

        if policy.forbid_ai:
            if attrs:
                kinds = ", ".join(sorted({a.kind for a in attrs}))
                findings.append(
                    Finding(
                        "error",
                        "AI_FORBIDDEN",
                        f"AI attribution found ({kinds}) but this project does not accept AI-written contributions.",
                        c.sha,
                    )
                )
            continue

        assisted = [a for a in attrs if a.kind == "assisted-by"]
        if assisted:
            assisted_seen = True

        if policy.forbid_attribution_trailers:
            for a in attrs:
                if a.kind == "assisted-by" or (a.kind == "co-author"):
                    findings.append(
                        Finding(
                            "error",
                            "TRAILER_NOT_ALLOWED",
                            f"Policy asks for disclosure in the PR description, not in commit trailers; remove '{a.key}: {a.value}'.",
                            c.sha,
                        )
                    )
            continue

        if policy.require_assisted_by:
            for a in attrs:
                if a.kind == "assisted-by" and not a.well_formed:
                    findings.append(
                        Finding(
                            "error",
                            "ASSISTED_BY_FORMAT",
                            f"Use 'Assisted-by: Tool:Model' (e.g. 'Assisted-by: ClaudeCode:claude-sonnet-4-5'); got '{a.value}'.",
                            c.sha,
                        )
                    )
            if attrs and not assisted:
                findings.append(
                    Finding(
                        "error",
                        "ASSISTED_BY_MISSING",
                        "This commit declares AI involvement somewhere but has no 'Assisted-by: Tool:Model' trailer.",
                        c.sha,
                    )
                )
            # A commit with no attribution at all is not an error: the linter cannot
            # know whether AI was used. Body disclosure covers the PR as a whole.
        else:
            for a in assisted:
                if not a.well_formed:
                    findings.append(
                        Finding(
                            "warning",
                            "ASSISTED_BY_FORMAT",
                            f"'Assisted-by' value looks incomplete: '{a.value}' (expected Tool:Model).",
                            c.sha,
                        )
                    )

    if policy.forbid_ai:
        if body_attrs or body_discloses:
            findings.append(
                Finding("error", "AI_FORBIDDEN", "The PR description declares AI involvement, which this project forbids.")
            )
        return findings

    if policy.require_assisted_by and not assisted_seen and (body_attrs or body_discloses):
        findings.append(
            Finding(
                "error",
                "ASSISTED_BY_MISSING",
                "The PR description declares AI involvement but no commit has an 'Assisted-by: Tool:Model' trailer.",
            )
        )

    if policy.require_body_disclosure and pr_body is not None:
        if ai_declared and not body_discloses_ai(pr_body):
            findings.append(
                Finding(
                    "error",
                    "BODY_DISCLOSURE_MISSING",
                    "Commits declare AI involvement but the PR description does not disclose it.",
                )
            )
        for a in body_attrs:
            if a.kind == "assisted-by" and not a.well_formed:
                findings.append(
                    Finding(
                        "warning",
                        "ASSISTED_BY_FORMAT",
                        f"PR body 'Assisted-by' value looks incomplete: '{a.value}' (expected Tool:Model).",
                    )
                )

    return findings
