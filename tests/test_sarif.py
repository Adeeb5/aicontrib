import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from aicontrib import sarif  # noqa: E402
from aicontrib.cli import main  # noqa: E402
from aicontrib.policy import Finding  # noqa: E402


def _git_repo(tmp_path):
    import subprocess

    repo = tmp_path / "repo"
    repo.mkdir()
    env = {"PATH": "/usr/bin:/bin", "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@e", "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@e"}
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, env=env, check=True)
    (repo / "a.txt").write_text("a\n")
    subprocess.run(["git", "add", "a.txt"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, env=env, check=True)
    (repo / "a.txt").write_text("b\n")
    subprocess.run(["git", "add", "a.txt"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "fix: thing\n\nAssisted-by: Copilot:gpt-5\n"], cwd=repo, env=env, check=True)
    return repo


def test_to_sarif_shape_and_rules():
    findings = [
        Finding("error", "AI_FORBIDDEN", "AI attribution found (assisted-by) but this project does not accept AI-written contributions.", "abcdef123456"),
        Finding("warning", "ASSISTED_BY_FORMAT", "value looks incomplete", "abcdef123456"),
    ]
    log = sarif.to_sarif(findings, mode="forbid", version="9.9.9", range_spec="main..HEAD")
    assert log["$schema"] == "https://json.schemastore.org/sarif-2.1.0.json"
    assert log["version"] == "2.1.0"
    run = log["runs"][0]
    driver = run["tool"]["driver"]
    assert driver["name"] == "aicontrib"
    assert driver["version"] == "9.9.9"
    assert [r["id"] for r in driver["rules"]] == ["AI_FORBIDDEN", "ASSISTED_BY_FORMAT"]
    assert all(r["shortDescription"]["text"] for r in driver["rules"])
    assert run["automationDetails"] == {"id": "aicontrib/forbid"}
    assert run["properties"] == {"mode": "forbid", "range": "main..HEAD"}
    results = run["results"]
    assert [r["level"] for r in results] == ["error", "warning"]
    assert results[0]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] == "commit/abcdef123456"
    assert results[0]["properties"]["commit"] == "abcdef123456"


def test_to_sarif_empty_findings():
    log = sarif.to_sarif([], mode="allow", version="1.0.0")
    assert log["runs"][0]["tool"]["driver"]["rules"] == []
    assert log["runs"][0]["results"] == []


def test_to_sarif_unknown_code_gets_generic_rule():
    log = sarif.to_sarif([Finding("error", "NEW_CODE", "msg", "")], mode="allow", version="1.0.0")
    rule = log["runs"][0]["tool"]["driver"]["rules"][0]
    assert rule["id"] == "NEW_CODE"
    assert "NEW_CODE" in rule["shortDescription"]["text"]
    result = log["runs"][0]["results"][0]
    assert "locations" not in result
    assert result["properties"]["commit"] is None


def test_cli_check_format_sarif_and_output_file(tmp_path, capsys, monkeypatch):
    repo = _git_repo(tmp_path)
    monkeypatch.chdir(repo)
    out = tmp_path / "out" / "aicontrib.sarif"
    code = main(["check", "--base", "HEAD~1", "--mode", "forbid", "--format", "sarif", "--output", str(out)])
    assert code == 1
    assert capsys.readouterr().out == ""
    log = json.loads(out.read_text())
    assert log["version"] == "2.1.0"
    assert log["runs"][0]["results"][0]["ruleId"] == "AI_FORBIDDEN"


def test_cli_check_sarif_prints_to_stdout(tmp_path, capsys, monkeypatch):
    repo = _git_repo(tmp_path)
    monkeypatch.chdir(repo)
    code = main(["check", "--base", "HEAD~1", "--mode", "forbid", "--format", "sarif"])
    assert code == 1
    log = json.loads(capsys.readouterr().out)
    assert log["runs"][0]["results"][0]["ruleId"] == "AI_FORBIDDEN"


def test_cli_check_format_json_matches_legacy_json_flag(tmp_path, capsys, monkeypatch):
    repo = _git_repo(tmp_path)
    monkeypatch.chdir(repo)
    assert main(["check", "--base", "HEAD~1", "--format", "json"]) == 0
    a = json.loads(capsys.readouterr().out)
    assert main(["check", "--base", "HEAD~1", "--json"]) == 0
    b = json.loads(capsys.readouterr().out)
    assert a == b


def test_cli_check_json_and_sarif_conflict(tmp_path, capsys, monkeypatch):
    repo = _git_repo(tmp_path)
    monkeypatch.chdir(repo)
    code = main(["check", "--base", "HEAD~1", "--json", "--format", "sarif"])
    assert code == 2
    assert "mutually exclusive" in capsys.readouterr().err
