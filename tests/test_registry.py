import json
import sys
import tomllib
import urllib.error
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from aicontrib import registry  # noqa: E402
from aicontrib.cli import main  # noqa: E402
from aicontrib.detect import Commit, parse_trailers  # noqa: E402
from aicontrib.policy import PRESETS, Policy, check  # noqa: E402
from aicontrib.preflight import classify_ai_policy  # noqa: E402


def test_every_registry_entry_is_valid():
    entries = registry.load_entries()
    assert len(entries) >= 18
    ids = [e["id"] for e in entries]
    assert len(ids) == len(set(ids))
    for entry in entries:
        assert registry.validate_entry(entry) == [], entry["id"]
        filename = registry.registry_dir().joinpath(f"{entry['id']}.json")
        assert filename.is_file(), f"{entry['id']} has no matching file"


def test_schema_matches_presets_and_entry_shape():
    schema = registry.schema()
    enum = schema["properties"]["preset"]["enum"]
    assert set(enum) == set(PRESETS)
    for entry in registry.load_entries():
        assert set(entry) <= set(schema["properties"])
        assert set(entry["policy"]) == set(schema["properties"]["policy"]["required"])


@pytest.mark.parametrize(
    "entry, fragment",
    [
        ({"id": "Bad_ID", "name": "x", "preset": "allow", "repos": ["o/r"],
          "policy": {"url": "https://e.com", "quote": "0123456789ab", "retrieved": "2026-01-01"}}, "kebab-case"),
        ({"id": "x", "name": "x", "preset": "nope", "repos": ["o/r"],
          "policy": {"url": "https://e.com", "quote": "0123456789ab", "retrieved": "2026-01-01"}}, "preset"),
        ({"id": "x", "name": "x", "preset": "allow",
          "policy": {"url": "https://e.com", "quote": "0123456789ab", "retrieved": "2026-01-01"}}, "at least one repo or org"),
        ({"id": "x", "name": "x", "preset": "allow", "repos": ["not-a-repo"],
          "policy": {"url": "https://e.com", "quote": "0123456789ab", "retrieved": "2026-01-01"}}, "owner/repo"),
        ({"id": "x", "name": "x", "preset": "allow", "repos": ["o/r"],
          "policy": {"url": "http://e.com", "quote": "0123456789ab", "retrieved": "2026-01-01"}}, "https URL"),
        ({"id": "x", "name": "x", "preset": "allow", "repos": ["o/r"],
          "policy": {"url": "https://e.com", "quote": "short", "retrieved": "2026-01-01"}}, "quote"),
        ({"id": "x", "name": "x", "preset": "allow", "repos": ["o/r"],
          "policy": {"url": "https://e.com", "quote": "0123456789ab", "retrieved": "23-01-2026"}}, "retrieved"),
        ({"id": "x", "name": "x", "preset": "allow", "repos": ["o/r"], "extra": 1,
          "policy": {"url": "https://e.com", "quote": "0123456789ab", "retrieved": "2026-01-01"}}, "unknown keys"),
    ],
)
def test_validate_entry_rejects_bad_data(entry, fragment):
    errors = registry.validate_entry(entry)
    assert errors and any(fragment in e for e in errors), errors


@pytest.mark.parametrize(
    "query, expected",
    [
        ("mastodon", "mastodon"),
        ("Mastodon", "mastodon"),
        ("mastodon/mastodon", "mastodon"),
        ("https://github.com/mastodon/mastodon.git", "mastodon"),
        ("github.com/NixOS/nixpkgs", "nixpkgs"),
        ("NixOS/nixpkgs", "nixpkgs"),
        ("nixpkgs", "nixpkgs"),
        ("nextcloud", "nextcloud"),
        ("nextcloud/server", "nextcloud"),
        ("WordPress/wordpress-develop", "wordpress"),
        ("DNSCrypt/doh-server", "dns-crypt-doh-server"),
    ],
)
def test_lookup_resolves_ids_names_repos_and_orgs(query, expected):
    entry = registry.lookup(registry.load_entries(), query)
    assert entry is not None and entry["id"] == expected


def test_lookup_returns_none_for_unknown_and_empty():
    entries = registry.load_entries()
    assert registry.lookup(entries, "definitely-not-a-project") is None
    assert registry.find_entries(entries, "   ") == []


def test_resolved_flags_follow_the_preset():
    entries = {e["id"]: e for e in registry.load_entries()}
    flags = registry.resolved_flags(entries["mastodon"])
    assert flags == {
        "forbid_ai": False,
        "forbid_attribution_trailers": False,
        "require_assisted_by": True,
        "require_body_disclosure": True,
    }
    assert registry.resolved_flags(entries["syncthing"])["forbid_ai"] is True
    assert registry.resolved_flags(entries["moby"])["forbid_attribution_trailers"] is True
    disclose = registry.resolved_flags(entries["caddy"])
    assert disclose["require_body_disclosure"] is True
    assert disclose["forbid_attribution_trailers"] is False


def test_to_toml_round_trips_through_policy(tmp_path):
    entries = {e["id"]: e for e in registry.load_entries()}
    for entry in entries.values():
        text = registry.to_toml(entry)
        parsed = tomllib.loads(text)
        assert parsed["mode"] == entry["preset"]
        path = tmp_path / f"{entry['id']}.toml"
        path.write_text(text, encoding="utf-8")
        policy = Policy.load(path)
        expected = Policy.from_mode(entry["preset"])
        assert policy.mode == expected.mode
        assert policy.forbid_ai == expected.forbid_ai
        assert policy.forbid_attribution_trailers == expected.forbid_attribution_trailers
        assert policy.require_assisted_by == expected.require_assisted_by
        assert policy.require_body_disclosure == expected.require_body_disclosure
        assert entry["policy"]["url"] in text
        assert entry["policy"]["quote"].replace('"', '\\"') in text


def test_render_entry_contains_provenance():
    entry = registry.lookup(registry.load_entries(), "stan")
    text = registry.render_entry(entry)
    assert "stan - Stan" in text
    assert entry["policy"]["url"] in text
    assert entry["policy"]["quote"] in text
    assert entry["policy"]["retrieved"] in text


def test_raw_url_converts_github_blob_and_strips_fragment():
    assert registry.raw_url(
        "https://github.com/docker/compose/blob/main/AI_POLICY.md#disclose"
    ) == "https://raw.githubusercontent.com/docker/compose/main/AI_POLICY.md"
    assert registry.raw_url("https://github.com/o/r/raw/v1/p.md") == (
        "https://raw.githubusercontent.com/o/r/v1/p.md"
    )
    assert registry.raw_url("https://www.debian.org/vote/2026/vote_002") == (
        "https://www.debian.org/vote/2026/vote_002"
    )


def test_page_to_text_strips_html_and_collapses_whitespace():
    html = (
        "<html><head><style>x{}</style></head><body>"
        "<script>alert('no')</script><p>Tell reviewers when AI wrote</p>"
        "<p>or shaped&nbsp;a meaningful part.</p></body></html>"
    )
    text = registry.page_to_text(html, "text/html; charset=utf-8")
    assert "alert" not in text and "x{}" not in text
    assert text == "Tell reviewers when AI wrote or shaped a meaningful part."


def test_verify_entry_accepts_wrapped_quotes():
    entry = {"policy": {"url": "https://example.invalid/p", "quote": "We do not accept contributions written by AI.", "retrieved": "2026-01-01"}}
    silence = lambda url: "intro\nWe do not accept\ncontributions written by AI.\noutro\n"  # noqa: E731
    assert registry.verify_entry(entry, silence) == []


def test_verify_entry_reports_missing_quote():
    entry = {"policy": {"url": "https://example.invalid/p", "quote": "We do not accept contributions written by AI.", "retrieved": "2026-01-01"}}
    problems = registry.verify_entry(entry, lambda url: "We welcome every contribution.")
    assert problems and "no longer found" in problems[0] and entry["policy"]["url"] in problems[0]


def test_verify_entry_reports_fetch_errors():
    entry = {"policy": {"url": "https://example.invalid/p", "quote": "We do not accept contributions written by AI.", "retrieved": "2026-01-01"}}

    def fail(url):
        raise urllib.error.URLError("offline")

    problems = registry.verify_entry(entry, fail)
    assert problems and "could not fetch" in problems[0]


def test_verify_entries_checks_every_entry():
    entries = [
        {"policy": {"url": "https://e.invalid/a", "quote": "alpha quote words", "retrieved": "2026-01-01"}},
        {"policy": {"url": "https://e.invalid/b", "quote": "beta quote words", "retrieved": "2026-01-01"}},
    ]
    results = registry.verify_entries(entries, lambda url: "only alpha quote words here")
    assert [bool(problems) for _, problems in results] == [False, True]


def test_cli_policy_list_json(capsys):
    assert main(["policy", "list", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert len(data) >= 18
    assert {e["preset"] for e in data} <= set(PRESETS)
    ids = [e["id"] for e in data]
    assert ids == sorted(ids)


def test_cli_policy_list_text(capsys):
    assert main(["policy", "list"]) == 0
    out = capsys.readouterr().out
    assert "mastodon" in out and "assisted-by-trailer" in out


def test_cli_policy_show_toml(capsys):
    assert main(["policy", "show", "moby/moby", "--toml"]) == 0
    out = capsys.readouterr().out
    parsed = tomllib.loads(out)
    assert parsed["mode"] == "disclose-in-body"
    assert parsed["forbid_attribution_trailers"] is True


def test_cli_policy_show_json_and_unknown(capsys):
    assert main(["policy", "show", "valkey", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["id"] == "valkey"
    assert main(["policy", "show", "not-a-project"]) == 2
    assert "no policy in the registry matches" in capsys.readouterr().err


def test_cli_policy_export_writes_and_respects_force(tmp_path, capsys):
    target = tmp_path / ".aicontrib.toml"
    args = ["policy", "export", "nextcloud", "--out", str(target)]
    assert main(args) == 0
    text = target.read_text(encoding="utf-8")
    assert tomllib.loads(text)["require_assisted_by"] is True
    assert "nextcloud" in text.lower()
    assert main(args) == 2
    assert "already exists" in capsys.readouterr().err
    assert main(args + ["--force"]) == 0


def test_cli_policy_export_needs_single_match(tmp_path, capsys):
    target = tmp_path / "out.toml"
    assert main(["policy", "export", "mastodon", "valkey", "--out", str(target)]) == 2
    assert not target.exists()


def test_cli_policy_verify_ok_and_stale(monkeypatch, capsys):
    monkeypatch.setattr(registry, "fetch_text", lambda url: "We do not accept contributions written by AI. " * 2 + "Assisted-by: X")
    assert main(["policy", "verify", "dns-crypt-doh-server"]) == 0
    assert "dns-crypt-doh-server: ok" in capsys.readouterr().out

    monkeypatch.setattr(registry, "fetch_text", lambda url: "nothing to see")
    assert main(["policy", "verify", "nextcloud", "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is False
    assert data["checked"] == 1 and data["entries"][0]["id"] == "nextcloud"


def test_cli_policy_verify_all_ok_with_fake_fetch(monkeypatch, capsys):
    quotes = {e["policy"]["url"]: e["policy"]["quote"] for e in registry.load_entries()}
    monkeypatch.setattr(registry, "fetch_text", lambda url: quotes[url])
    assert main(["policy", "verify"]) == 0
    assert "18/18 registry entries verified" in capsys.readouterr().out


def test_cli_policy_verify_reports_unmatched_query(capsys):
    assert main(["policy", "verify", "nope-nope"]) == 2
    assert "no policy in the registry matches" in capsys.readouterr().err


def test_cli_policy_schema(capsys):
    assert main(["policy", "schema"]) == 0
    schema = json.loads(capsys.readouterr().out)
    assert schema["required"] == ["id", "name", "preset", "policy"]


def test_disclose_preset_allows_trailers_but_requires_body():
    policy = Policy.from_mode("disclose")
    commit = Commit(
        sha="a" * 40,
        author="A",
        committer="A",
        subject="fix: thing",
        body="fix: thing\n\nAssisted-by: ClaudeCode:claude-sonnet-4-5",
        trailers=parse_trailers("fix: thing\n\nAssisted-by: ClaudeCode:claude-sonnet-4-5"),
    )
    assert [f.code for f in check([commit], policy, pr_body="Used Claude to draft this.")] == []
    codes = [f.code for f in check([commit], policy, pr_body="")]
    assert "BODY_DISCLOSURE_MISSING" in codes


def test_classify_ai_policy_distinguishes_disclose_from_trailer_forbidden():
    disclose = (
        "If you use AI to generate a pull request, you must clearly disclose this in your submission.\n"
    )
    assert classify_ai_policy(disclose)[0] == "disclose"
    docker = (
        "Disclose AI usage in the issue or PR description.\n"
        "Skip the AI attribution trailer. Disclosure belongs in the PR description, not the commit message.\n"
    )
    assert classify_ai_policy(docker)[0] == "disclose-in-body"
