import json
from pathlib import Path

import pytest

from aicontrib.cli import main
from aicontrib.detect import find_body_attributions, find_attributions
from aicontrib.sarif import RULES
from aicontrib.spec import (
    SPEC_VERSION,
    load_vectors,
    run_conformance,
    run_vector,
    spec_summary,
)
from aicontrib.spec import make_commit

ROOT = Path(__file__).resolve().parents[1]


def test_bundled_conformance_passes():
    report = run_conformance()
    assert report["spec_version"] == SPEC_VERSION == "1.0"
    assert report["ok"] is True
    assert report["total"] >= 40
    assert report["passed"] == report["total"]
    assert report["failed"] == 0


def test_spec_summary_matches_registry_and_presets():
    summary = spec_summary()
    assert summary["spec_version"] == "1.0"
    assert summary["document"].endswith("/SPEC.md")
    assert set(summary["presets"]) == {"allow", "assisted-by-trailer", "disclose", "disclose-in-body", "forbid"}
    assert set(summary["codes"]) == set(RULES)
    assert summary["conformance_vectors"] == len(load_vectors()["vectors"])


def test_spec_document_exists_and_documents_contract():
    text = (ROOT / "SPEC.md").read_text(encoding="utf-8")
    assert "# aicontrib specification 1.0" in text
    for preset in spec_summary()["presets"]:
        assert preset in text
    for code in spec_summary()["codes"]:
        assert code in text
    for needle in ("Assisted-by", "Tool:Model", "conformance.json", "assisted-by-trailer"):
        assert needle in text


def test_cli_conformance_and_spec_json(capsys):
    assert main(["conformance", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is True and data["failed"] == 0

    assert main(["spec", "--json"]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["spec_version"] == "1.0"


def test_cli_conformance_text_output(capsys):
    assert main(["conformance"]) == 0
    out = capsys.readouterr().out
    assert "conformance" in out and "passed" in out and "FAIL" not in out


def test_vector_failure_is_reported(tmp_path, capsys):
    data = load_vectors()
    data["vectors"] = [
        {
            "id": "synthetic/failing",
            "input": {"commit": "fix: one\n\nAssisted-by: ClaudeCode:claude-sonnet-4-5\n"},
            "expect": {"commit_attributions": []},
        }
    ]
    path = tmp_path / "vectors.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    report = run_conformance(path)
    assert report["ok"] is False
    assert report["failed"] == 1
    failure = report["results"][0]["failures"][0]
    assert failure["field"] == "commit_attributions"
    assert failure["expected"] == []
    assert failure["actual"] == [["assisted-by", True]]

    assert main(["conformance", "--file", str(path), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False


def test_missing_file_or_bad_version_is_rejected(tmp_path, capsys):
    assert main(["conformance", "--file", str(tmp_path / "nope.json")]) == 2
    assert "cannot read conformance vectors" in capsys.readouterr().err

    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"spec_version": "0.9", "vectors": [{"id": "x"}]}), encoding="utf-8")
    with pytest.raises(ValueError, match="spec_version"):
        load_vectors(bad)

    bad.write_text(json.dumps({"spec_version": "1.0", "vectors": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="non-empty"):
        load_vectors(bad)


def test_multiple_trailers_in_one_block_are_both_detected():
    commit = make_commit(
        "feat: one\n\nAssisted-by: Cursor:gpt-5\nCo-Authored-By: Claude <noreply@anthropic.com>\n"
    )
    attrs = find_attributions(commit)
    assert [a.kind for a in attrs] == ["assisted-by", "co-author"]
    assert all(a.well_formed for a in attrs)


def test_pr_body_blockquote_and_bullet_trailers_are_detected():
    for body in ("> Assisted-by: Codex:gpt-5.2", "- Assisted-by: Codex:gpt-5.2", "* Assisted-by: Codex:gpt-5.2"):
        attrs = find_body_attributions(body)
        assert [(a.kind, a.well_formed) for a in attrs] == [("assisted-by", True)], body


def test_vector_helper_matches_fields():
    vector = {
        "id": "synthetic/findings",
        "input": {
            "preset": "forbid",
            "commit": "fix: one\n",
            "pr_body": "I used Claude to draft this.",
        },
        "expect": {"findings": [["error", "AI_FORBIDDEN"]]},
    }
    assert run_vector(vector) == {"id": "synthetic/findings", "ok": True, "failures": []}
