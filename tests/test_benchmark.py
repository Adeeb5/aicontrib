import json
from pathlib import Path

import pytest

from aicontrib.benchmark import DEFAULT_CORPUS, evaluate, format_report, load_corpus, predict
from aicontrib.cli import main


def test_bundled_corpus_is_valid_and_balanced():
    items = load_corpus()
    assert len(items) == 143
    assert len({item["id"] for item in items}) == 143
    kinds = [item["kind"] for item in items]
    assert kinds.count("commit") == 60
    assert kinds.count("pr-body") == 83
    positives = sum(1 for item in items if item["ai_attribution"])
    assert positives == 68
    assert len(items) - positives == 75
    categories = {item["category"] for item in items}
    assert len(categories) >= 15
    assert any(cat.startswith("hard-negative") for cat in categories)


def test_bundled_corpus_scores_perfectly():
    report = evaluate(load_corpus())
    assert report["false_positives"] == 0
    assert report["false_negatives"] == 0
    assert report["precision"] == 1.0
    assert report["recall"] == 1.0
    assert report["f1"] == 1.0
    assert report["accuracy"] == 1.0
    assert report["errors"] == []
    for kind in ("commit", "pr-body"):
        assert report["by_kind"][kind]["accuracy"] == 1.0
    assert all(c["correct"] == c["total"] for c in report["categories"].values())


def test_predict_dispatches_by_kind():
    assert predict(
        {
            "kind": "commit",
            "text": "fix: one\n\nAssisted-by: ClaudeCode:claude-sonnet-4-5\n",
        }
    )
    assert not predict({"kind": "commit", "text": "fix: typo in readme\n"})
    assert predict({"kind": "pr-body", "text": "I used Claude to draft the tests."})
    assert not predict({"kind": "pr-body", "text": "Adds an AI-powered search box."})


def test_load_corpus_validates_lines(tmp_path):
    path = tmp_path / "corpus.jsonl"
    path.write_text('{"id": "a", "kind": "commit", "text": "x", "ai_attribution": true, "category": "c"}\n')
    assert len(load_corpus(path)) == 1

    path.write_text("{not json}\n")
    with pytest.raises(ValueError, match="invalid JSON"):
        load_corpus(path)

    path.write_text('{"id": "a", "kind": "commit", "text": "x", "ai_attribution": true}\n')
    with pytest.raises(ValueError, match="missing field"):
        load_corpus(path)

    path.write_text('{"id": "a", "kind": "diff", "text": "x", "ai_attribution": true, "category": "c"}\n')
    with pytest.raises(ValueError, match="kind must be one of"):
        load_corpus(path)

    path.write_text('{"id": "a", "kind": "commit", "text": "x", "ai_attribution": "yes", "category": "c"}\n')
    with pytest.raises(ValueError, match="true or false"):
        load_corpus(path)

    line = '{"id": "a", "kind": "commit", "text": "x", "ai_attribution": true, "category": "c"}\n'
    path.write_text(line + line)
    with pytest.raises(ValueError, match="duplicate id"):
        load_corpus(path)

    path.write_text("\n")
    with pytest.raises(ValueError, match="empty"):
        load_corpus(path)

    with pytest.raises(OSError):
        load_corpus(tmp_path / "missing.jsonl")


def test_misclassified_item_is_reported(tmp_path):
    path = tmp_path / "corpus.jsonl"
    positives = '{"id": "a", "kind": "pr-body", "text": "I used Claude.", "ai_attribution": true, "category": "prose"}\n'
    mislabeled = '{"id": "b", "kind": "commit", "text": "fix: one\\n\\nAssisted-by: Claude:opus\\n", "ai_attribution": false, "category": "negative"}\n'
    path.write_text(positives + mislabeled, encoding="utf-8")
    report = evaluate(load_corpus(path))
    assert report["true_positives"] == 1
    assert report["false_positives"] == 1
    assert report["false_negatives"] == 0
    assert report["precision"] == 0.5
    assert report["recall"] == 1.0
    assert report["errors"][0]["id"] == "b"
    assert report["errors"][0]["error"] == "false_positive"
    assert report["errors"][0]["predicted"] is True
    assert "misclassified" in format_report(report)
    assert "b [false_positive]" in format_report(report)


def test_format_report_on_perfect_run():
    text = format_report(evaluate(load_corpus()))
    assert "Benchmark corpus: 143 items" in text
    assert "precision 100.0%" in text
    assert "misclassified: none" in text


def test_cli_benchmark_text_json_kind_and_fail(tmp_path, capsys):
    assert main(["benchmark"]) == 0
    out = capsys.readouterr().out
    assert "Benchmark corpus: 143 items" in out
    assert "precision 100.0%" in out

    assert main(["benchmark", "--json", "--kind", "commit"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["total"] == 60
    assert data["by_kind"]["pr-body"]["total"] == 0
    assert data["by_kind"]["commit"]["accuracy"] == 1.0

    with pytest.raises(SystemExit) as exc:
        main(["benchmark", "--kind", "nope"])
    assert exc.value.code == 2

    path = tmp_path / "corpus.jsonl"
    path.write_text(
        '{"id": "a", "kind": "pr-body", "text": "I used Claude.", "ai_attribution": false, "category": "prose"}\n',
        encoding="utf-8",
    )
    assert main(["benchmark", "--corpus", str(path)]) == 0
    capsys.readouterr()
    assert main(["benchmark", "--corpus", str(path), "--fail-on-error"]) == 1
    assert "a [false_positive]" in capsys.readouterr().out

    assert main(["benchmark", "--corpus", str(tmp_path / "missing.jsonl")]) == 2
    assert "aicontrib:" in capsys.readouterr().err


def test_bundled_corpus_path_is_packaged():
    assert DEFAULT_CORPUS.is_file()
    assert DEFAULT_CORPUS.parent.name == "benchmark"
