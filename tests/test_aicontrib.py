from pathlib import Path
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from aicontrib.cli import main  # noqa: E402
from aicontrib.detect import (  # noqa: E402
    Commit,
    body_discloses_ai,
    find_attributions,
    find_body_attributions,
    parse_trailers,
)
from aicontrib.policy import Policy, check  # noqa: E402


def commit(msg, sha="abc123", author="Adeeb <a@example.com>"):
    return Commit(sha=sha, author=author, committer=author, subject=msg.splitlines()[0], body=msg, trailers=parse_trailers(msg))


# ---------- trailers ----------

def test_trailers_parsed_from_last_block():
    tr = parse_trailers("fix: thing\n\nSome prose.\n\nAssisted-by: ClaudeCode:claude-sonnet-4-5\nSigned-off-by: Adeeb <a@x>\n")
    assert [(t.key, t.value) for t in tr] == [
        ("Assisted-by", "ClaudeCode:claude-sonnet-4-5"),
        ("Signed-off-by", "Adeeb <a@x>"),
    ]


def test_prose_only_body_has_no_trailers():
    assert parse_trailers("fix: thing\n\nFixes: the bug in the parser\nbecause reasons\n") == []


def test_continued_trailer_value():
    tr = parse_trailers("x\n\nAssisted-by: ClaudeCode:\n claude-sonnet-4-5\n")
    assert tr[0].value == "ClaudeCode: claude-sonnet-4-5"


# ---------- detection ----------

def test_detects_assisted_by_ai():
    a = find_attributions(commit("x\n\nAssisted-by: Copilot:gpt-5\n"))
    assert [(x.kind, x.well_formed) for x in a] == [("assisted-by", True)]


def test_human_assisted_by_is_not_ai():
    assert find_attributions(commit("x\n\nAssisted-by: Jane Doe\n")) == []


def test_detects_ai_coauthor():
    a = find_attributions(commit("x\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n"))
    assert [x.kind for x in a] == ["co-author"]


def test_human_coauthor_is_not_ai():
    assert find_attributions(commit("x\n\nCo-Authored-By: Adeeb <a@b.c>\n")) == []


def test_detects_generated_with_footer():
    a = find_attributions(commit("x\n\n🤖 Generated with Claude Code\n"))
    assert [x.kind for x in a] == ["footer"]


def test_malformed_assisted_by_value():
    a = find_attributions(commit("x\n\nAssisted-by: Claude:\n"))
    assert a and not a[0].well_formed


def test_body_disclosure_forms():
    assert body_discloses_ai("I used Claude to draft the tests.")
    assert body_discloses_ai("Assisted-by: Cursor:gpt-5")
    assert not body_discloses_ai("Fixes #12.\n\nRefactors the parser.")
    assert not body_discloses_ai("")


def test_body_attributions():
    kinds = [a.kind for a in find_body_attributions("blah\n\nAssisted-by: Claude:opus\n\nCo-Authored-By: Copilot <x@y>")]
    assert kinds == ["assisted-by", "co-author"]


# ---------- policy engine ----------

def test_assisted_by_mode_ok():
    p = Policy.from_mode("assisted-by-trailer")
    c = [commit("x\n\nAssisted-by: ClaudeCode:claude-sonnet-4-5\n")]
    assert check(c, p, "AI was used to write this fix.") == []


def test_assisted_by_mode_missing_body_disclosure():
    p = Policy.from_mode("assisted-by-trailer")
    c = [commit("x\n\nAssisted-by: ClaudeCode:claude-sonnet-4-5\n")]
    codes = [f.code for f in check(c, p, "Fixes #12.")]
    assert codes == ["BODY_DISCLOSURE_MISSING"]


def test_assisted_by_mode_requires_trailer_when_footer_present():
    p = Policy.from_mode("assisted-by-trailer")
    c = [commit("x\n\nGenerated with Claude Code\n")]
    codes = [f.code for f in check(c, p, "") ]
    assert "ASSISTED_BY_MISSING" in codes


def test_plain_human_commit_passes():
    p = Policy.from_mode("assisted-by-trailer")
    c = [commit("fix: typo in readme\n\nSigned-off-by: Adeeb <a@b.c>\n")]
    assert check(c, p, "Fixes a typo.") == []


def test_disclose_in_body_forbids_trailers():
    p = Policy.from_mode("disclose-in-body")
    c = [commit("x\n\nAssisted-by: ClaudeCode:claude-sonnet-4-5\n")]
    assert [f.code for f in check(c, p, "I used Claude.")] == ["TRAILER_NOT_ALLOWED"]
    c2 = [commit("x\n\nSigned-off-by: Adeeb <a@b.c>\n")]
    assert check(c2, p, "I used Claude to draft this.") == []


def test_forbid_mode():
    p = Policy.from_mode("forbid")
    c = [commit("x\n\nCo-Authored-By: Copilot <x@y>\n")]
    assert [f.code for f in check(c, p)] == ["AI_FORBIDDEN"]
    assert check([commit("human\n")], p, "all mine") == []
    assert [f.code for f in check([commit("human\n")], p, "Generated with Claude Code")] == ["AI_FORBIDDEN"]


def test_allow_mode_only_warns_on_format():
    p = Policy.from_mode("allow")
    c = [commit("x\n\nAssisted-by: Claude:\n")]
    fs = check(c, p, "")
    assert [(f.level, f.code) for f in fs] == [("warning", "ASSISTED_BY_FORMAT")]


def test_ignore_authors():
    p = Policy.from_mode("forbid")
    p.ignore_authors = ["[bot]"]
    c = [commit("x\n\nAssisted-by: Claude:opus\n", author="dependabot[bot] <bot@x>")]
    assert check(c, p) == []


def test_config_load_from_toml(tmp_path, monkeypatch):
    (tmp_path / ".aicontrib.toml").write_text('mode = "forbid"\n', encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert Policy.load().forbid_ai


# ---------- CLI end to end on a real git repo ----------

@pytest.fixture()
def repo(tmp_path):
    def g(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)
    g("init", "-q", "-b", "main")
    g("config", "user.name", "Adeeb")
    g("config", "user.email", "adeeb@example.com")
    (tmp_path / "a.txt").write_text("hello\n")
    g("add", ".")
    g("commit", "-q", "-m", "feat: first")
    (tmp_path / "a.txt").write_text("hello world\n")
    g("add", ".")
    g(
        "commit",
        "-q",
        "-m",
        "feat: second\n\nAssisted-by: ClaudeCode:claude-sonnet-4-5",
    )
    return tmp_path


def test_cli_check_fails_without_body_disclosure(repo, monkeypatch, capsys):
    monkeypatch.chdir(repo)
    code = main(["check", "--mode", "assisted-by-trailer", "--pr-body-text", "Fixes #1."])
    out = capsys.readouterr().out
    assert code == 1 and "BODY_DISCLOSURE_MISSING" in out


def test_cli_check_passes_with_body_disclosure(repo, monkeypatch, capsys):
    monkeypatch.chdir(repo)
    code = main(["check", "--mode", "assisted-by-trailer", "--pr-body-text", "Drafted with Claude, reviewed by me."])
    assert code == 0 and "ok" in capsys.readouterr().out


def test_cli_json_output(repo, monkeypatch, capsys):
    monkeypatch.chdir(repo)
    import json

    code = main(["check", "--mode", "forbid", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert code == 1 and data["ok"] is False and data["findings"][0]["code"] == "AI_FORBIDDEN"


def test_cli_init_and_presets(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["init", "--mode", "disclose-in-body"]) == 0
    assert "forbid_attribution_trailers = true" in (tmp_path / ".aicontrib.toml").read_text()
    capsys.readouterr()
    assert main(["presets"]) == 0
    assert "disclose-in-body" in capsys.readouterr().out


def test_bare_revision_checks_only_that_commit(repo, monkeypatch, capsys):
    monkeypatch.chdir(repo)
    from aicontrib.gitio import normalize_range, read_commits

    assert normalize_range("HEAD") == "HEAD~1..HEAD"
    assert len(read_commits(normalize_range("HEAD"))) == 1
    assert len(read_commits(normalize_range("HEAD~1..HEAD"))) == 1


def test_commit_msg_file_mode(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    msg = tmp_path / "COMMIT_EDITMSG"
    msg.write_text("feat: thing\n\nAssisted-by: Claude:\n# Please enter the commit message\n", encoding="utf-8")
    code = main(["check", "--commit-msg-file", str(msg), "--mode", "assisted-by-trailer"])
    out = capsys.readouterr().out
    assert code == 1 and "ASSISTED_BY_FORMAT" in out


def test_commit_msg_file_clean(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    msg = tmp_path / "COMMIT_EDITMSG"
    msg.write_text("feat: thing\n\nAssisted-by: ClaudeCode:claude-sonnet-4-5\n", encoding="utf-8")
    code = main(["check", "--commit-msg-file", str(msg), "--mode", "assisted-by-trailer"])
    assert code == 0 and "ok" in capsys.readouterr().out


def test_body_only_attribution_requires_commit_trailer():
    p = Policy.from_mode("assisted-by-trailer")
    c = [commit("fix: typo\n\nSigned-off-by: Adeeb <a@b.c>\n")]
    codes = [f.code for f in check(c, p, "Assisted-by: ClaudeCode:claude-sonnet-4-5")]
    assert "ASSISTED_BY_MISSING" in codes


def test_body_and_commit_trailer_pass():
    p = Policy.from_mode("assisted-by-trailer")
    c = [commit("x\n\nAssisted-by: ClaudeCode:claude-sonnet-4-5\n")]
    assert check(c, p, "Assisted-by: ClaudeCode:claude-sonnet-4-5") == []


def test_cli_strict_treats_warnings_as_errors(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    msg = tmp_path / "COMMIT_EDITMSG"
    msg.write_text("feat: thing\n\nAssisted-by: Claude:\n", encoding="utf-8")
    code = main(["check", "--commit-msg-file", str(msg), "--mode", "allow", "--strict"])
    out = capsys.readouterr().out
    assert code == 1 and "error: ASSISTED_BY_FORMAT" in out


def test_cli_pr_body_from_stdin(repo, monkeypatch, capsys):
    import io

    monkeypatch.chdir(repo)
    monkeypatch.setattr(sys, "stdin", io.StringIO("I used Claude to draft this change."))
    code = main(["check", "--mode", "assisted-by-trailer", "--pr-body", "-"])
    assert code == 0 and "ok" in capsys.readouterr().out
