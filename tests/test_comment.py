import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest  # noqa: E402

from aicontrib import comment  # noqa: E402
from aicontrib.cli import main  # noqa: E402

REPORT = {
    "ok": False,
    "mode": "forbid",
    "range": "main..HEAD",
    "commits_checked": 2,
    "findings": [
        {"level": "error", "code": "AI_FORBIDDEN", "message": "AI attribution found | pipe", "commit": "abcdef1234567890"},
        {"level": "warning", "code": "ASSISTED_BY_FORMAT", "message": "value looks incomplete", "commit": None},
    ],
}


def test_render_comment_with_findings_has_marker_table_and_escape():
    body = comment.render_comment(REPORT)
    assert body.startswith(comment.MARKER)
    assert "**1 error(s), 1 warning(s)** in 2 commit(s) checked (mode `forbid`)." in body
    assert "| error | `AI_FORBIDDEN` | `abcdef12` | AI attribution found \\| pipe |" in body
    assert "| warning | `ASSISTED_BY_FORMAT` | - | value looks incomplete |" in body
    assert "https://github.com/Adeeb5/aicontrib#checks" in body


def test_render_comment_clean_report():
    body = comment.render_comment({"ok": True, "mode": "disclose", "commits_checked": 3, "findings": []})
    assert body.startswith(comment.MARKER)
    assert "No findings in 3 commit(s) checked (mode `disclose`)." in body


class Recorder:
    def __init__(self, comments):
        self.comments = comments
        self.calls = []

    def __call__(self, method, url, token, payload=None, timeout=20.0):
        self.calls.append((method, url, token, payload))
        if method == "GET":
            return 200, self.comments
        if method == "PATCH":
            return 200, {"id": self.comments[0]["id"]}
        return 201, {"id": 99}


def test_upsert_comment_creates_when_marker_missing():
    rec = Recorder([{"id": 1, "body": "unrelated review"}, {"id": 2, "body": "no marker here"}])
    action, cid = comment.upsert_comment("o/r", 12, "body " + comment.MARKER, "tok", request=rec)
    assert (action, cid) == ("created", 99)
    assert rec.calls[-1][0] == "POST"
    assert rec.calls[-1][1] == f"{comment.API}/repos/o/r/issues/12/comments"
    assert rec.calls[-1][3] == {"body": "body " + comment.MARKER}


def test_upsert_comment_updates_existing_marker_comment():
    rec = Recorder([{"id": 5, "body": comment.MARKER + "\nold"}, {"id": 6, "body": "other"}])
    action, cid = comment.upsert_comment("o/r", 12, comment.MARKER + "\nnew", "tok", request=rec)
    assert (action, cid) == ("updated", 5)
    assert rec.calls[-1][0] == "PATCH"
    assert rec.calls[-1][1] == f"{comment.API}/repos/o/r/issues/comments/5"
    assert rec.calls[-1][3] == {"body": comment.MARKER + "\nnew"}


def test_upsert_comment_requires_token():
    with pytest.raises(RuntimeError, match="GITHUB_TOKEN"):
        comment.upsert_comment("o/r", 1, "x", "", request=Recorder([]))


def _setup_report(tmp_path, monkeypatch):
    report = tmp_path / "report.json"
    report.write_text(json.dumps(REPORT))
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"number": 42}}))
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.setenv("GITHUB_TOKEN", "envtoken")
    return report


def test_cli_comment_reads_event_payload(tmp_path, capsys, monkeypatch):
    report = _setup_report(tmp_path, monkeypatch)
    rec = Recorder([])
    monkeypatch.setattr(comment, "_request", rec)
    assert main(["comment", "--report", str(report)]) == 0
    assert "created PR comment on owner/repo#42" in capsys.readouterr().out
    assert rec.calls[0][2] == "envtoken"
    assert rec.calls[0][1].endswith("/repos/owner/repo/issues/42/comments?per_page=100")


def test_cli_comment_falls_back_to_ref_and_flags(tmp_path, capsys, monkeypatch):
    report = _setup_report(tmp_path, monkeypatch)
    monkeypatch.delenv("GITHUB_EVENT_PATH")
    monkeypatch.setenv("GITHUB_REF", "refs/pull/77/merge")
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    rec = Recorder([])
    monkeypatch.setattr(comment, "_request", rec)
    assert main(["comment", "--report", str(report)]) == 0
    assert "/issues/77/comments" in rec.calls[0][1]


def test_cli_comment_missing_pr_returns_2(tmp_path, capsys, monkeypatch):
    report = _setup_report(tmp_path, monkeypatch)
    monkeypatch.delenv("GITHUB_EVENT_PATH")
    assert main(["comment", "--report", str(report)]) == 2
    assert "pull request number" in capsys.readouterr().err


def test_cli_comment_bad_report_and_api_failure(tmp_path, capsys, monkeypatch):
    assert main(["comment", "--report", str(tmp_path / "missing.json")]) == 2
    assert "cannot read report" in capsys.readouterr().err

    report = _setup_report(tmp_path, monkeypatch)

    def failing(method, url, token, payload=None, timeout=20.0):
        raise RuntimeError("GitHub API returned 403 while listing comments")

    monkeypatch.setattr(comment, "_request", failing)
    assert main(["comment", "--report", str(report)]) == 2
    assert "403" in capsys.readouterr().err
