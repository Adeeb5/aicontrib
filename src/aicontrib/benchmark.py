"""Hand-labelled detection benchmark: corpus loader, evaluator and report."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from .detect import Commit, body_discloses_ai, find_attributions, parse_trailers

DEFAULT_CORPUS = Path(__file__).with_name("benchmark") / "corpus.jsonl"
KINDS = ("commit", "pr-body")
REQUIRED_KEYS = ("id", "kind", "text", "ai_attribution", "category")


def load_corpus(path: Path | None = None) -> list[dict]:
    """Load and validate a JSONL corpus. ``None`` selects the bundled corpus."""
    target = Path(path) if path is not None else DEFAULT_CORPUS
    items: list[dict] = []
    seen: set[str] = set()
    with target.open(encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except ValueError as exc:
                raise ValueError(f"{target}:{lineno}: invalid JSON: {exc}") from exc
            missing = [key for key in REQUIRED_KEYS if key not in item]
            if missing:
                raise ValueError(f"{target}:{lineno}: missing field(s): {', '.join(missing)}")
            if item["kind"] not in KINDS:
                raise ValueError(f"{target}:{lineno}: kind must be one of {', '.join(KINDS)}")
            if not isinstance(item["ai_attribution"], bool):
                raise ValueError(f"{target}:{lineno}: ai_attribution must be true or false")
            if item["id"] in seen:
                raise ValueError(f"{target}:{lineno}: duplicate id {item['id']!r}")
            seen.add(item["id"])
            items.append(item)
    if not items:
        raise ValueError(f"{target}: corpus is empty")
    return items


def predict(item: dict) -> bool:
    """Return whether the detector finds an AI attribution in one corpus item."""
    if item["kind"] == "commit":
        text = item["text"]
        commit = Commit(
            sha="0" * 40,
            author="corpus",
            committer="corpus",
            subject=text.splitlines()[0] if text else "",
            body=text,
            trailers=parse_trailers(text),
        )
        return bool(find_attributions(commit))
    return body_discloses_ai(item["text"])


def _metrics(tp: int, fp: int, tn: int, fn: int) -> dict:
    total = tp + fp + tn + fn
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    if precision is None or recall is None:
        f1 = None
    elif precision + recall == 0:
        f1 = 0.0
    else:
        f1 = 2 * precision * recall / (precision + recall)
    return {
        "total": total,
        "true_positives": tp,
        "false_positives": fp,
        "true_negatives": tn,
        "false_negatives": fn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "accuracy": (tp + tn) / total if total else None,
    }


def evaluate(items: list[dict]) -> dict:
    """Score the detector on labelled items and return overall, per-kind and error data."""
    counts = {"tp": 0, "fp": 0, "tn": 0, "fn": 0}
    by_kind_counts = {kind: {"tp": 0, "fp": 0, "tn": 0, "fn": 0} for kind in KINDS}
    categories: Counter = Counter()
    category_ok: Counter = Counter()
    confused: dict[tuple[bool, str], int] = Counter()
    errors: list[dict] = []

    for item in items:
        expected = item["ai_attribution"]
        predicted = predict(item)
        if expected and predicted:
            counts["tp"] += 1
            by_kind_counts[item["kind"]]["tp"] += 1
            cell = "tp"
        elif expected and not predicted:
            counts["fn"] += 1
            by_kind_counts[item["kind"]]["fn"] += 1
            cell = "fn"
        elif not expected and predicted:
            counts["fp"] += 1
            by_kind_counts[item["kind"]]["fp"] += 1
            cell = "fp"
        else:
            counts["tn"] += 1
            by_kind_counts[item["kind"]]["tn"] += 1
            cell = "tn"
        categories[item["category"]] += 1
        if cell in ("tp", "tn"):
            category_ok[item["category"]] += 1
        else:
            confused[(expected, item["category"])] += 1
            errors.append(
                {
                    "id": item["id"],
                    "kind": item["kind"],
                    "category": item["category"],
                    "expected": expected,
                    "predicted": predicted,
                    "error": "false_negative" if expected else "false_positive",
                    "text": item["text"],
                }
            )

    report = _metrics(counts["tp"], counts["fp"], counts["tn"], counts["fn"])
    report["positives"] = sum(1 for item in items if item["ai_attribution"])
    report["negatives"] = report["total"] - report["positives"]
    report["by_kind"] = {
        kind: _metrics(
            by_kind_counts[kind]["tp"],
            by_kind_counts[kind]["fp"],
            by_kind_counts[kind]["tn"],
            by_kind_counts[kind]["fn"],
        )
        for kind in KINDS
    }
    report["categories"] = {
        name: {"total": categories[name], "correct": category_ok[name]}
        for name in sorted(categories)
    }
    report["errors"] = errors
    return report


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def format_report(report: dict) -> str:
    lines = [
        f"Benchmark corpus: {report['total']} items "
        f"({report['positives']} with AI attribution, {report['negatives']} without)",
        f"TP {report['true_positives']}  FP {report['false_positives']}  "
        f"TN {report['true_negatives']}  FN {report['false_negatives']}",
        f"precision {_pct(report['precision'])}  recall {_pct(report['recall'])}  "
        f"F1 {_pct(report['f1'])}  accuracy {_pct(report['accuracy'])}",
        "by kind:",
    ]
    for kind, m in report["by_kind"].items():
        lines.append(
            f"  {kind:<8} n={m['total']:<3} precision={_pct(m['precision'])} "
            f"recall={_pct(m['recall'])} F1={_pct(m['f1'])} accuracy={_pct(m['accuracy'])}"
        )
    if report["errors"]:
        lines.append("misclassified:")
        for err in report["errors"]:
            lines.append(
                f"  {err['id']} [{err['error']}] {err['category']}: {err['text'].splitlines()[-1][:100]}"
            )
    else:
        lines.append("misclassified: none")
    return "\n".join(lines)


def cmd_benchmark(args) -> int:
    try:
        items = load_corpus(Path(args.corpus) if args.corpus else None)
    except (OSError, ValueError) as exc:
        import sys

        print(f"aicontrib: {exc}", file=sys.stderr)
        return 2
    if getattr(args, "kind", None):
        items = [item for item in items if item["kind"] == args.kind]
        if not items:
            import sys

            print(f"aicontrib: no items of kind {args.kind}", file=sys.stderr)
            return 2
    report = evaluate(items)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(format_report(report))
    if getattr(args, "fail_on_error", False) and report["errors"]:
        return 1
    return 0
