import json
import subprocess

import pytest

from aicontrib.audit import audit_commits, format_audit, run_audit
from aicontrib.cli import main
from aicontrib.policy import Policy
from aicontrib.spec import make_commit

GOOD = "feat: add parser\n\nAssisted-by: ClaudeCode:claude-sonnet-4-5\n"
BAD_FORMAT = "feat: bad format\n\nAssisted-by: Claude:\n"
PLAIN = "fix: typo in readme\n"


def _commits(messages, author="Dev <dev@example.com>"):
    return [
        make_commit(message, author=author, sha=f"{i + 1:040d}")
        for i, message in enumerate(messages)
    ]


def test_audit_metrics_for_mixed_history():
    policy = Policy.from_mode("assisted-by-trailer")
    report = audit_commits(_commits([PLAIN, GOOD, BAD_FORMAT]), policy)
    assert report["total_commits"] == 3
    assert report["ignored_commits"] == 0
    assert report["ai_declared_commits"] == 2
    assert report["adoption"] == pytest.approx(2 / 3)
    assert report["compliant_declared_commits"] == 1
    assert report["compliance"] == 0.5
    assert report["clean_commits"] == 2
    assert report["clean_rate"] == pytest.approx(2 / 3)
    assert report["errors"] == 1
    assert report["warnings"] == 0
    assert report["by_code"] == {"ASSISTED_BY_FORMAT": 1}
    assert report["by_kind"] == {"assisted-by": 2}
    assert report["tools"] == {"ClaudeCode": 1, "Claude": 1}
    assert len(report["violations"]) == 1
    v = report["violations"][0]
    assert v["sha"] == "0" * 12
    assert v["subject"] == "feat: bad format"
    assert v["codes"] == ["ASSISTED_BY_FORMAT"]


def test_audit_forbid_policy_has_zero_compliance_when_ai_declared():
    policy = Policy.from_mode("forbid")
    report = audit_commits(_commits([GOOD]), policy)
    assert report["ai_declared_commits"] == 1
    assert report["adoption"] == 1.0
    assert report["compliant_declared_commits"] == 0
    assert report["compliance"] == 0.0
    assert report["errors"] == 1
    assert report["by_code"] == {"AI_FORBIDDEN": 1}


def test_audit_handles_no_ai_declared_commits():
    report = audit_commits(_commits([PLAIN, "docs: update readme\n"]), Policy.from_mode("disclose"))
    assert report["total_commits"] == 2
    assert report["ai_declared_commits"] == 0
    assert report["adoption"] == 0.0
    assert report["compliance"] is None
    assert report["clean_commits"] == 2
    assert report["clean_rate"] == 1.0
    assert report["by_code"] == {}
    assert report["tools"] == {}
    text = format_audit({"mode": "disclose", "range": "HEAD", **report})
    assert "compliance)" in text
    assert "n/a" in text
    assert "PR descriptions are not inspected" in text


def test_audit_ignores_bot_authors_and_excludes_them_from_metrics():
    policy = Policy.from_mode("assisted-by-trailer")
    policy.ignore_authors = ["[bot]"]
    commits = _commits([GOOD, BAD_FORMAT])
    commits.append(
        make_commit(
            "chore: deps\n\nAssisted-by: Claude:opus\n",
            author="dependabot[bot] <bot@example.com>",
            sha="f" * 40,
        )
    )
    report = audit_commits(commits, policy)
    assert report["total_commits"] == 2
    assert report["ignored_commits"] == 1
    assert report["ai_declared_commits"] == 2
    assert report["tools"] == {"ClaudeCode": 1, "Claude": 1}
    assert report["errors"] == 1
    assert len(report["violations"]) == 1


def test_audit_counts_footer_and_coauthor_attribution_kinds():
    policy = Policy.from_mode("assisted-by-trailer")
    commits = _commits(
        [
            "fix: one\n\nCo-Authored-By: Copilot <copilot@github.com>\n",
            "fix: two\n\nGenerated with Claude Code\n",
        ]
    )
    report = audit_commits(commits, policy)
    assert report["by_kind"] == {"co-author": 1, "footer": 1}
    assert report["tools"] == {"Copilot": 1}


def test_format_audit_lists_violations_and_truncates():
    policy = Policy.from_mode("forbid")
    commits = _commits([GOOD] * 22)
    report = audit_commits(commits, policy)
    text = format_audit({"mode": "forbid", "range": "HEAD", **report})
    assert "range=HEAD mode=forbid" in text
    assert "22 error(s)" in text
    assert "and 2 more" in text
    assert "by code: AI_FORBIDDEN=22" in text


def _git(cwd, *args, author=None):
    env = None
    cmd = ["git", *args]
    if author:
        cmd = ["git", "-c", f"user.name={author}", "-c", f"user.email={author}@example.com", *args]
    subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, env=env)


@pytest.fixture()
def repo(tmp_path):
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "config", "user.name", "Dev")
    _git(tmp_path, "config", "user.email", "dev@example.com")
    for i, (message, author) in enumerate(
        [
            ("fix: plain", None),
            ("feat: good\n\nAssisted-by: ClaudeCode:claude-sonnet-4-5\n", None),
            ("feat: bad\n\nAssisted-by: Claude:\n", None),
            ("chore: bot\n\nAssisted-by: Claude:opus\n", "dependabot[bot]"),
        ]
    ):
        (tmp_path / f"f{i}.txt").write_text(f"{i}\n")
        _git(tmp_path, "add", f"f{i}.txt")
        if author:
            _git(tmp_path, "commit", "-q", "-m", message, author=author)
        else:
            _git(tmp_path, "commit", "-q", "-m", message)
    return tmp_path


def test_run_audit_reads_git_history_and_limit(repo):
    policy = Policy.from_mode("assisted-by-trailer")
    policy.ignore_authors = ["[bot]"]
    report = run_audit("HEAD", policy, cwd=repo)
    assert report["range"] == "HEAD"
    assert report["total_commits"] == 3
    assert report["ignored_commits"] == 1
    assert report["ai_declared_commits"] == 2
    assert report["errors"] == 1

    limited = run_audit("HEAD", policy, cwd=repo, limit=2)
    assert limited["ignored_commits"] == 1
    assert limited["total_commits"] == 1
    assert limited["errors"] == 1

    with pytest.raises(ValueError, match="--limit"):
        run_audit("HEAD", policy, cwd=repo, limit=0)


def test_cli_audit_json_and_strict(repo, monkeypatch, capsys):
    monkeypatch.chdir(repo)
    assert main(["audit", "HEAD", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["mode"] == "assisted-by-trailer"
    assert data["total_commits"] == 4
    assert data["ai_declared_commits"] == 3
    assert data["errors"] >= 1

    assert main(["audit", "HEAD", "--strict"]) == 1
    out = capsys.readouterr().out
    assert "aicontrib audit: range=HEAD mode=assisted-by-trailer" in out
    assert "violations:" in out

    assert main(["audit", "HEAD", "--mode", "allow", "--strict"]) == 0
    capsys.readouterr()
    assert main(["audit", "not-a-range", "--json"]) == 2
    assert "aicontrib:" in capsys.readouterr().err

    assert main(["audit", "HEAD", "--limit", "0"]) == 2
    assert "--limit" in capsys.readouterr().err


def test_cli_audit_uses_config(repo, monkeypatch, capsys):
    (repo / ".aicontrib.toml").write_text('mode = "forbid"\nignore_authors = ["[bot]"]\n', encoding="utf-8")
    monkeypatch.chdir(repo)
    assert main(["audit", "HEAD"]) == 0
    out = capsys.readouterr().out
    assert "mode=forbid" in out
    assert "ignored authors: 1" in out
    assert "AI_FORBIDDEN" in out
