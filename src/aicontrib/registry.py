"""Curated registry of AI contribution policies.

Each entry records the preset that fits a project's published policy together with
the source URL, a verbatim quote and the date it was retrieved. The quote is the
provenance anchor: ``verify_entry`` re-fetches the source and reports projects whose
policy text no longer contains it, so stale entries surface before they mislead
anybody.

The registry ships inside the package (``aicontrib/registry/*.json``) and is
validated against ``schema.json`` by the test suite. Entries are plain data; this
module only contains stdlib code.
"""

from __future__ import annotations

import html
import json
import re
import urllib.error
import urllib.request
from importlib import resources
from typing import Callable

from .policy import PRESETS

USER_AGENT = "aicontrib-registry (+https://github.com/Adeeb5/aicontrib)"
TIMEOUT = 20.0

ID_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
REPO_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
ORG_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+$")

ENTRY_KEYS = {"id", "name", "preset", "repos", "orgs", "urls", "policy", "notes"}
POLICY_KEYS = {"url", "quote", "retrieved"}

_FETCH = Callable[[str], str]


def registry_dir():
    """The installed registry directory (works from a wheel or a source checkout)."""
    return resources.files("aicontrib").joinpath("registry")


def schema() -> dict:
    """The JSON Schema shipped next to the entries."""
    return json.loads(registry_dir().joinpath("schema.json").read_text(encoding="utf-8"))


def load_entries() -> list[dict]:
    """Every registry entry, sorted by id."""
    entries = []
    for item in registry_dir().iterdir():
        name = item.name
        if not name.endswith(".json") or name == "schema.json":
            continue
        entries.append(json.loads(item.read_text(encoding="utf-8")))
    return sorted(entries, key=lambda e: e["id"])


def validate_entry(entry: dict) -> list[str]:
    """Structural checks for one entry; returns a list of problems (empty when valid)."""
    errors: list[str] = []
    if not isinstance(entry, dict):
        return ["entry must be a JSON object"]
    unknown = sorted(set(entry) - ENTRY_KEYS)
    if unknown:
        errors.append(f"unknown keys: {', '.join(unknown)}")
    for key in ("id", "name", "preset", "policy"):
        if key not in entry:
            errors.append(f"missing required key: {key}")
    if not errors and not ID_PATTERN.match(entry["id"]):
        errors.append(f"id must be lowercase kebab-case: {entry['id']!r}")
    if "preset" in entry and entry["preset"] not in PRESETS:
        errors.append(f"preset {entry['preset']!r} is not one of {', '.join(PRESETS)}")
    if "repos" in entry:
        repos = entry["repos"]
        if not isinstance(repos, list) or not repos or not all(
            isinstance(r, str) and REPO_PATTERN.match(r) for r in repos
        ):
            errors.append("repos must be a non-empty list of owner/repo strings")
        elif len(set(repos)) != len(repos):
            errors.append("repos contains duplicates")
    if "orgs" in entry:
        orgs = entry["orgs"]
        if not isinstance(orgs, list) or not orgs or not all(
            isinstance(o, str) and ORG_PATTERN.match(o) for o in orgs
        ):
            errors.append("orgs must be a non-empty list of organization names")
        elif len(set(orgs)) != len(orgs):
            errors.append("orgs contains duplicates")
    if not entry.get("repos") and not entry.get("orgs"):
        errors.append("entry needs at least one repo or org")
    if "urls" in entry and not (
        isinstance(entry["urls"], list)
        and all(isinstance(u, str) and u.startswith("https://") for u in entry["urls"])
    ):
        errors.append("urls must be a list of https URLs")
    policy = entry.get("policy")
    if isinstance(policy, dict):
        unknown = sorted(set(policy) - POLICY_KEYS)
        if unknown:
            errors.append(f"policy has unknown keys: {', '.join(unknown)}")
        url = policy.get("url", "")
        if not (isinstance(url, str) and url.startswith("https://")):
            errors.append("policy.url must be an https URL")
        quote = policy.get("quote", "")
        if not (isinstance(quote, str) and len(quote) >= 12):
            errors.append("policy.quote must be a verbatim quote of at least 12 characters")
        if not (isinstance(policy.get("retrieved"), str) and DATE_PATTERN.match(policy["retrieved"])):
            errors.append("policy.retrieved must be a YYYY-MM-DD date")
    elif "policy" in entry:
        errors.append("policy must be an object with url, quote and retrieved")
    for key in ("name", "notes"):
        if key in entry and not (isinstance(entry[key], str) and entry[key].strip()):
            errors.append(f"{key} must be a non-empty string")
    return errors


def _normalize_query(query: str) -> str:
    q = query.strip().lower()
    q = re.sub(r"^https?://(?:www\.)?github\.com/", "", q)
    q = re.sub(r"^github\.com/", "", q)
    q = re.sub(r"\.git$", "", q)
    return q.rstrip("/")


def find_entries(entries: list[dict], query: str) -> list[dict]:
    """Entries matching a project id, name, owner/repo, organization or GitHub URL."""
    q = _normalize_query(query)
    if not q:
        return []
    owner = q.split("/", 1)[0] if "/" in q else None
    matches = []
    for entry in entries:
        names = {entry["id"].lower(), entry["name"].lower()}
        repos = {r.lower() for r in entry.get("repos", [])}
        orgs = {o.lower() for o in entry.get("orgs", [])}
        repo_names = {r.split("/", 1)[1] for r in repos if "/" in r}
        if (
            q in names
            or q in repos
            or q in orgs
            or q in repo_names
            or (owner is not None and owner in orgs)
        ):
            matches.append(entry)
    return matches


def lookup(entries: list[dict], query: str) -> dict | None:
    """The single entry for ``query``, or None when nothing matches."""
    matches = find_entries(entries, query)
    return matches[0] if matches else None


def resolved_flags(entry: dict) -> dict[str, bool]:
    """The four policy switches a registry entry resolves to."""
    preset = PRESETS[entry["preset"]]
    return {
        "forbid_ai": bool(preset["forbid_ai"]),
        "forbid_attribution_trailers": bool(preset["forbid_attribution_trailers"]),
        "require_assisted_by": bool(preset["require_assisted_by"]),
        "require_body_disclosure": bool(preset["require_body_disclosure"]),
    }


def _escaped(text: str) -> str:
    """Escape text for a TOML basic string."""
    return text.replace("\\", "\\\\").replace('"', '\\"')


def to_toml(entry: dict) -> str:
    """Render a ready-to-use .aicontrib.toml for an entry, with provenance comments."""
    flags = resolved_flags(entry)
    policy = entry["policy"]
    lines = [
        "# aicontrib configuration generated from the policy registry",
        f"# project: {entry['name']} ({entry['id']})",
        f"# source: {policy['url']}",
        f"# retrieved: {policy['retrieved']}",
        f'# quote: "{_escaped(policy["quote"])}"',
        "#",
        f"# preset: {PRESETS[entry['preset']]['summary']}",
        "",
        f'mode = "{entry["preset"]}"',
        "",
        f"forbid_ai = {str(flags['forbid_ai']).lower()}",
        f"forbid_attribution_trailers = {str(flags['forbid_attribution_trailers']).lower()}",
        f"require_assisted_by = {str(flags['require_assisted_by']).lower()}",
        f"require_body_disclosure = {str(flags['require_body_disclosure']).lower()}",
        "",
    ]
    if entry.get("notes"):
        lines.append(f"# Notes: {entry['notes']}")
        lines.append("")
    return "\n".join(lines)


def render_entry(entry: dict) -> str:
    """Human-readable summary of one registry entry."""
    policy = entry["policy"]
    lines = [
        f"{entry['id']} - {entry['name']}",
        f"  preset: {entry['preset']}",
    ]
    if entry.get("repos"):
        lines.append(f"  repositories: {', '.join(entry['repos'])}")
    if entry.get("orgs"):
        lines.append(f"  organizations: {', '.join(entry['orgs'])}")
    if entry.get("urls"):
        lines.append(f"  home: {', '.join(entry['urls'])}")
    lines.append(f"  policy: {policy['url']} (retrieved {policy['retrieved']})")
    lines.append(f"  quote: {policy['quote']}")
    if entry.get("notes"):
        lines.append(f"  notes: {entry['notes']}")
    return "\n".join(lines)


def _is_github_blob(url: str) -> bool:
    return bool(re.match(r"https://github\.com/[^/]+/[^/]+/(?:blob|raw)/", url))


def raw_url(url: str) -> str:
    """Turn GitHub blob/raw page URLs into raw content URLs; leave others unchanged."""
    url = url.split("#", 1)[0]
    match = re.match(
        r"https://github\.com/([^/]+)/([^/]+)/(?:blob|raw)/([^/]+)/(.+)", url
    )
    if match:
        owner, repo, ref, path = match.groups()
        return f"https://raw.githubusercontent.com/{owner}/{repo}/{ref}/{path}"
    return url


def normalize(text: str) -> str:
    """Collapse whitespace so line wrapping in a source page does not break quotes."""
    return re.sub(r"\s+", " ", text).strip()


def page_to_text(body: str, content_type: str = "") -> str:
    """Plain text from a fetched policy page: strip HTML when the response is HTML."""
    if "html" in content_type.lower():
        body = re.sub(r"(?is)<(script|style|textarea|pre)[^>]*>.*?</\1>", " ", body)
        body = re.sub(r"(?s)<[^>]+>", " ", body)
        body = html.unescape(body)
    return normalize(body)


def fetch_text(url: str, timeout: float = TIMEOUT) -> str:
    """Fetch a policy URL and return normalized visible text."""
    target = raw_url(url)
    request = urllib.request.Request(target, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        content_type = response.headers.get("Content-Type", "")
        body = response.read().decode("utf-8", errors="replace")
    if target.startswith("https://raw.githubusercontent.com/"):
        return normalize(body)
    return page_to_text(body, content_type)


def verify_entry(entry: dict, fetch: _FETCH | None = None) -> list[str]:
    """Re-fetch the entry's source; return problems, empty when the quote is still there."""
    fetch = fetch or fetch_text
    policy = entry["policy"]
    try:
        text = fetch(policy["url"])
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return [f"could not fetch {policy['url']}: {exc}"]
    if normalize(policy["quote"]) in normalize(text):
        return []
    return [f"quote no longer found at {policy['url']}: {policy['quote']!r}"]


def verify_entries(
    entries: list[dict], fetch: _FETCH | None = None
) -> list[tuple[dict, list[str]]]:
    """Verify several entries; returns (entry, problems) for every entry checked."""
    return [(entry, verify_entry(entry, fetch)) for entry in entries]
