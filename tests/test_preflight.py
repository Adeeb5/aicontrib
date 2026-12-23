from pathlib import Path
import base64
import json
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from aicontrib.cli import main  # noqa: E402
from aicontrib.preflight import (  # noqa: E402
    CAUTION,
    GO,
    STOP,
    GitHubClient,
    Report,
    classify_ai_policy,
    format_report,
    parse_repo,
    run_preflight,
)


def b64(text: str) -> dict:
    return {"encoding": "base64", "content": base64.b64encode(text.encode()).decode()}


class FakeClient:
    """Answers GitHub REST paths from an exact-match table (query strings ignored)."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def get(self, path):
        self.calls.append(path)
        key = path.split("?", 1)[0]
        return self.routes.get(key)


def base_routes(**overrides):
    routes = {
        "/repos/o/r": {"default_branch": "main", "stargazers_count": 10, "pushed_at": "2026-12-22T00:00:00Z"},
        "/repos/o/r/pulls": [
            {"merged_at": "2026-12-20T00:00:00Z", "author_association": "NONE"},
            {"merged_at": "2026-12-19T00:00:00Z", "author_association": "CONTRIBUTOR"},
            {"merged_at": None, "author_association": "NONE"},
        ],
        "/repos/o/r/contents": [],
        "/repos/o/r/issues/7": {"state": "open", "user": {"login": "reporter"}, "assignees": [], "body": "It crashes."},
        "/repos/o/r/issues/7/timeline": [],
        "/repos/o/r/issues/7/comments": [],
    }
    routes.update(overrides)
    return routes


def test_parse_repo_accepts_slug_and_url():
    assert parse_repo("o/r") == "o/r"
    assert parse_repo("https://github.com/o/r") == "o/r"
    assert parse_repo("https://github.com/o/r.git") == "o/r"
    assert parse_repo("https://github.com/o/r/pull/3") == "o/r"


def test_parse_repo_rejects_nonsense():
    try:
        parse_repo("not a repo")
    except ValueError as exc:
        assert "owner/repo" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_classify_ai_policy_detects_assisted_by_rule():
    text = (
        "# Contributing\n"
        "AI-assisted contributions are welcome.\n"
        "Commits must include an `Assisted-by: Tool:Model` trailer.\n"
    )
    mode, evidence = classify_ai_policy(text)
    assert mode == "assisted-by-trailer"
    assert any("Assisted-by" in line for line in evidence)


def test_classify_ai_policy_detects_disclosure_rule():
    mode, evidence = classify_ai_policy(
        "If you used an AI tool you must disclose this in the PR description.\n"
    )
    assert mode == "disclose-in-body"
    assert evidence


def test_classify_ai_policy_detects_prohibition():
    mode, evidence = classify_ai_policy(
        "AI-generated contributions will be rejected. Please keep the code your own.\n"
    )
    assert mode == "forbid"
    assert "rejected" in evidence[0]


def test_classify_ai_policy_detects_welcome():
    mode, evidence = classify_ai_policy("AI-assisted contributions are welcome here.\n")
    assert mode == "allow"
    assert evidence


def test_classify_ai_policy_silent_when_no_ai_text():
    assert classify_ai_policy("Fork the repo, run pytest, open a pull request.\n") == (None, [])


def test_disabled_pull_requests_stop():
    report = run_preflight(FakeClient(base_routes(**{"/repos/o/r": {"has_pull_requests": False}})), "o/r")
    assert report.verdict == STOP
    assert [c.code for c in report.checks if c.level == "stop"] == ["PULL_REQUESTS_DISABLED"]


def test_archived_repository_stops():
    report = run_preflight(FakeClient(base_routes(**{"/repos/o/r": {"archived": True}})), "o/r")
    assert report.verdict == STOP
    assert any(c.code == "ARCHIVED" for c in report.checks)


def test_missing_repository_stops():
    report = run_preflight(FakeClient({"/repos/o/r": None}), "o/r", 7)
    assert report.verdict == STOP
    assert report.checks[0].code == "REPO_NOT_FOUND"


def test_collaborators_only_contributing_stops():
    routes = base_routes(
        **{
            "/repos/o/r/contents": [
                {"name": "CONTRIBUTING.md", "type": "file", "path": "CONTRIBUTING.md"},
            ],
            "/repos/o/r/contents/CONTRIBUTING.md": b64(
                "Pull requests are limited to users that are collaborators.\n"
            ),
        }
    )
    report = run_preflight(FakeClient(routes), "o/r")
    assert report.verdict == STOP
    assert any(c.code == "COLLABORATORS_ONLY" for c in report.checks)


def test_forbidden_ai_policy_stops():
    routes = base_routes(
        **{
            "/repos/o/r/contents": [
                {"name": "AGENTS.md", "type": "file", "path": "AGENTS.md"},
            ],
            "/repos/o/r/contents/AGENTS.md": b64("No AI-generated code. AI-generated contributions will be rejected.\n"),
        }
    )
    report = run_preflight(FakeClient(routes), "o/r")
    assert report.verdict == STOP
    assert any(c.code == "AI_FORBIDDEN" for c in report.checks)
    assert report.suggested_mode == "forbid"
    assert any(c.code == "AGENT_FILE" for c in report.checks)


def test_disclosure_requirement_is_caution_and_suggests_mode():
    routes = base_routes(
        **{
            "/repos/o/r/contents": [
                {"name": "CONTRIBUTING.md", "type": "file", "path": "CONTRIBUTING.md"},
            ],
            "/repos/o/r/contents/CONTRIBUTING.md": b64(
                "Commits must include an `Assisted-by: Tool:Model` trailer. Sign the CLA first.\n"
            ),
        }
    )
    report = run_preflight(FakeClient(routes), "o/r")
    assert report.verdict == CAUTION
    assert report.suggested_mode == "assisted-by-trailer"
    codes = {c.code for c in report.checks}
    assert {"AI_DISCLOSURE_REQUIRED", "CLA"} <= codes


def test_dco_is_informational():
    routes = base_routes(
        **{
            "/repos/o/r/contents": [
                {"name": "CONTRIBUTING.md", "type": "file", "path": "CONTRIBUTING.md"},
            ],
            "/repos/o/r/contents/CONTRIBUTING.md": b64("Developer Certificate of Origin: use git commit -s.\n"),
        }
    )
    report = run_preflight(FakeClient(routes), "o/r")
    assert report.verdict == GO
    assert any(c.code == "DCO" for c in report.checks)


def test_maintainer_approval_required_is_caution():
    routes = base_routes(
        **{
            "/repos/o/r/contents": [
                {"name": "CONTRIBUTING.md", "type": "file", "path": "CONTRIBUTING.md"},
            ],
            "/repos/o/r/contents/CONTRIBUTING.md": b64(
                "Wait for a maintainer to assign the issue before opening a pull request.\n"
            ),
        }
    )
    report = run_preflight(FakeClient(routes), "o/r")
    assert report.verdict == CAUTION
    assert any(c.code == "MAINTAINER_APPROVAL" for c in report.checks)


def test_no_outside_merges_is_caution():
    pulls = [{"merged_at": "2026-12-20T00:00:00Z", "author_association": "MEMBER"}]
    report = run_preflight(FakeClient(base_routes(**{"/repos/o/r/pulls": pulls})), "o/r")
    assert report.verdict == CAUTION
    assert any(c.code == "NO_OUTSIDE_MERGES" for c in report.checks)


def test_clean_repo_and_issue_go():
    report = run_preflight(FakeClient(base_routes()), "o/r", 7)
    assert report.verdict == GO
    assert report.facts["recent_outside_merged"] == 2
    assert report.facts["issue_comments"] == 0


def test_assigned_issue_stops():
    issue = {"state": "open", "user": {"login": "reporter"}, "assignees": [{"login": "someone"}], "body": ""}
    report = run_preflight(FakeClient(base_routes(**{"/repos/o/r/issues/7": issue})), "o/r", 7)
    assert report.verdict == STOP
    assert any(c.code == "ASSIGNED" and "someone" in c.message for c in report.checks)


def test_closed_issue_stops():
    issue = {"state": "closed", "user": {"login": "reporter"}, "assignees": [], "body": ""}
    report = run_preflight(FakeClient(base_routes(**{"/repos/o/r/issues/7": issue})), "o/r", 7)
    assert report.verdict == STOP
    assert any(c.code == "ISSUE_CLOSED" for c in report.checks)


def test_issue_that_is_a_pull_request_stops():
    issue = {"state": "open", "user": {"login": "reporter"}, "assignees": [], "body": "", "pull_request": {}}
    report = run_preflight(FakeClient(base_routes(**{"/repos/o/r/issues/7": issue})), "o/r", 7)
    assert report.verdict == STOP
    assert any(c.code == "NOT_AN_ISSUE" for c in report.checks)


def test_open_linked_pull_request_stops():
    timeline = [
        {
            "event": "cross-referenced",
            "source": {"issue": {"number": 99, "state": "open", "pull_request": {"url": "x"}}},
        }
    ]
    report = run_preflight(FakeClient(base_routes(**{"/repos/o/r/issues/7/timeline": timeline})), "o/r", 7)
    assert report.verdict == STOP
    assert any(c.code == "OPEN_PR_LINKED" and "#99" in c.message for c in report.checks)


def test_closed_linked_pull_request_does_not_stop():
    timeline = [
        {
            "event": "cross-referenced",
            "source": {"issue": {"number": 99, "state": "closed", "pull_request": {"url": "x"}}},
        }
    ]
    report = run_preflight(FakeClient(base_routes(**{"/repos/o/r/issues/7/timeline": timeline})), "o/r", 7)
    assert report.verdict == GO


def test_claim_comment_is_caution():
    comments = [
        {"user": {"login": "helper", "type": "User"}, "body": "I'll take this one and open a PR today."},
        {"user": {"login": "dependabot[bot]", "type": "Bot"}, "body": "I will fix this automatically."},
    ]
    report = run_preflight(FakeClient(base_routes(**{"/repos/o/r/issues/7/comments": comments})), "o/r", 7)
    assert report.verdict == CAUTION
    claim = [c for c in report.checks if c.code == "CLAIM_COMMENT"]
    assert claim and "helper" in claim[0].message
    assert "dependabot" not in claim[0].message


def test_reporter_offering_patch_is_caution():
    issue = {
        "state": "open",
        "user": {"login": "reporter"},
        "assignees": [],
        "body": "Found this bug. I can send a PR if you want.",
    }
    report = run_preflight(FakeClient(base_routes(**{"/repos/o/r/issues/7": issue})), "o/r", 7)
    assert report.verdict == CAUTION
    assert any(c.code == "REPORTER_OFFERS_PATCH" for c in report.checks)


def test_format_report_orders_stop_first():
    report = Report(repo="o/r", issue=3)
    report.add("info", "I", "info line")
    report.add("stop", "S", "stop line")
    report.add("caution", "C", "caution line")
    text = format_report(report)
    lines = text.splitlines()
    assert lines[0] == "preflight o/r issue #3"
    assert [ln.split()[0] for ln in lines[1:4]] == ["stop", "caution", "info"]
    assert lines[-1] == "verdict: STOP"


def test_cli_preflight_json_exit_codes(monkeypatch, capsys):
    class Stub:
        def __init__(self, *args, **kwargs):
            pass

        def get(self, path):
            return FakeClient(base_routes()).get(path)

    monkeypatch.setattr("aicontrib.cli.GitHubClient", Stub)
    code = main(["preflight", "o/r", "7", "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["verdict"] == GO
    assert payload["issue"] == 7

    class StopStub(Stub):
        def get(self, path):
            return FakeClient({"/repos/o/r": {"archived": True}}).get(path)

    monkeypatch.setattr("aicontrib.cli.GitHubClient", StopStub)
    assert main(["preflight", "o/r"]) == 2
    assert "verdict: STOP" in capsys.readouterr().out


def test_cli_preflight_bad_repo_exits_2(capsys):
    assert main(["preflight", "not a repo"]) == 2
    assert "owner/repo" in capsys.readouterr().err


def test_github_client_reads_token_from_environment(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "")
    assert GitHubClient().token == ""
    monkeypatch.setenv("GITHUB_TOKEN", "placeholder")
    assert GitHubClient().token == "placeholder"


def test_forbids_unattended_ai_agents():
    text = (
        "## Generative AI / LLM Policy\n"
        "Every contribution has to be backed by a human. No LLM bots in Co-authored-by lines.\n"
        "Absolutely no unsupervised agentic tools.\n"
    )
    mode, evidence = classify_ai_policy(text)
    assert mode == "forbid"
    assert evidence


def test_generic_ai_policy_text_asks_for_review():
    mode, evidence = classify_ai_policy(
        "We have a generative AI policy: talk to us before using large models.\n"
    )
    assert mode == "review"
    assert evidence


def test_state_inside_a_url_is_not_a_disclosure_rule():
    text = "See [Durable execution](https://example.com/docs/ai/restate/overview/) for details.\n"
    assert classify_ai_policy(text) == (None, [])


def test_negated_cla_mention_is_not_a_cla():
    routes = base_routes(
        **{
            "/repos/o/r/contents": [
                {"name": "CONTRIBUTING.md", "type": "file", "path": "CONTRIBUTING.md"},
            ],
            "/repos/o/r/contents/CONTRIBUTING.md": b64(
                "Since we do not have a formal Contributor License Agreement (CLA), you keep your copyright.\n"
            ),
        }
    )
    report = run_preflight(FakeClient(routes), "o/r")
    assert not any(c.code == "CLA" for c in report.checks)


def test_readme_prose_does_not_drive_the_policy_verdict():
    routes = base_routes(
        **{
            "/repos/o/r/contents": [
                {"name": "README.md", "type": "file", "path": "README.md"},
            ],
            "/repos/o/r/contents/README.md": b64(
                "Our generative AI integration mentions every product feature.\n"
                "Pull requests are limited to users that are collaborators.\n"
            ),
        }
    )
    report = run_preflight(FakeClient(routes), "o/r")
    assert report.verdict == GO
    assert report.facts["policy_files"] == ["README.md"]


def test_unspecified_ai_policy_is_caution_without_preset():
    routes = base_routes(
        **{
            "/repos/o/r/contents": [
                {"name": "AI_POLICY.md", "type": "file", "path": "AI_POLICY.md"},
            ],
            "/repos/o/r/contents/AI_POLICY.md": b64("This project has a generative AI policy. Ask first.\n"),
        }
    )
    report = run_preflight(FakeClient(routes), "o/r")
    assert report.verdict == CAUTION
    assert report.suggested_mode is None
    assert any(c.code == "AI_POLICY_UNSPECIFIED" for c in report.checks)


@pytest.mark.parametrize(
    "body",
    [
        "I have a small fix with tests ready. May I open a PR?",
        "Happy to open one PR with both fixes and parametrised tests if useful.",
        "If it is wanted, I can send a PR with congruence tests.",
    ],
)
def test_reporter_offering_patch_phrasings(body):
    issue = {"state": "open", "user": {"login": "reporter"}, "assignees": [], "body": body}
    report = run_preflight(FakeClient(base_routes(**{"/repos/o/r/issues/7": issue})), "o/r", 7)
    assert any(c.code == "REPORTER_OFFERS_PATCH" for c in report.checks), body


@pytest.mark.parametrize(
    "body",
    [
        "Are you already working on the PR? I can cover the config path too.",
        "May I open a PR for this?",
    ],
)
def test_comment_claim_phrasings(body):
    comments = [{"user": {"login": "helper", "type": "User"}, "body": body}]
    report = run_preflight(FakeClient(base_routes(**{"/repos/o/r/issues/7/comments": comments})), "o/r", 7)
    assert any(c.code == "CLAIM_COMMENT" and "helper" in c.message for c in report.checks), body


def test_claim_comment_with_ready_patch_is_flagged():
    comments = [
        {
            "user": {"login": "gardemia-desing", "type": "User"},
            "body": "Hi! I'd like to work on this one. I have a small change ready that recognizes a literal keyword.",
        }
    ]
    report = run_preflight(FakeClient(base_routes(**{"/repos/o/r/issues/7/comments": comments})), "o/r", 7)
    assert any(c.code == "CLAIM_COMMENT" and "gardemia-desing" in c.message for c in report.checks)
