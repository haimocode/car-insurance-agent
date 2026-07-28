"""Validate and merge real agent review artifacts without semantic inference."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
REQUIRED = {"pair_id", "label", "reason", "evidence", "confidence"}


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".gz":
        with path.open("wb") as raw:
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as compressed:
                with io.TextIOWrapper(compressed, encoding="utf-8", newline="") as stream:
                    for row in rows:
                        stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        return
    with path.open("wt", encoding="utf-8", newline="") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def validate_reviews(path: Path, expected_ids: set[str]) -> dict[str, dict[str, Any]]:
    rows = read_jsonl(path)
    if len(rows) != len(expected_ids):
        raise ValueError(f"{path}: expected {len(expected_ids)} rows, got {len(rows)}")
    mapped: dict[str, dict[str, Any]] = {}
    for row in rows:
        if set(row) != REQUIRED or row.get("label") not in {0, 1, 2}:
            raise ValueError(f"{path}: invalid review row {row}")
        if not isinstance(row.get("confidence"), (int, float)) or not 0 <= float(row["confidence"]) <= 1:
            raise ValueError(f"{path}: invalid confidence")
        pair_id = str(row["pair_id"])
        if pair_id in mapped:
            raise ValueError(f"{path}: duplicate pair_id {pair_id}")
        mapped[pair_id] = row
    if set(mapped) != expected_ids:
        raise ValueError(f"{path}: pair IDs do not match blind packet")
    return mapped


def gwet_ac2(a: list[int], b: list[int]) -> float | None:
    """Gwet AC2 with quadratic ordinal weights for the 0/1/2 rubric."""
    if not a or len(a) != len(b):
        return None
    categories = (0, 1, 2)
    weights = {(i, j): 1 - ((i - j) / 2) ** 2 for i in categories for j in categories}
    observed = sum(weights[(x, y)] for x, y in zip(a, b)) / len(a)
    pooled = {item: (a.count(item) + b.count(item)) / (2 * len(a)) for item in categories}
    expected_disagreement = sum((1 - weights[(i, j)]) * pooled[i] * pooled[j] for i in categories for j in categories)
    expected_agreement = 1 - expected_disagreement
    denominator = 1 - expected_agreement
    return round((observed - expected_agreement) / denominator, 6) if denominator else 1.0


def merge(args: argparse.Namespace) -> dict[str, Any]:
    blind = read_jsonl(args.blind)
    blind_ids = {str(row["pair_id"]) for row in blind}
    if len(blind_ids) != len(blind):
        raise ValueError("blind packet has duplicate pair IDs")
    a = validate_reviews(args.review_a, blind_ids)
    b = validate_reviews(args.review_b, blind_ids)
    disagreements = {pair_id for pair_id in blind_ids if a[pair_id]["label"] != b[pair_id]["label"]}
    if args.emit_adjudication_blind and disagreements:
        write_jsonl(args.emit_adjudication_blind, [row for row in blind if row["pair_id"] in disagreements])
    adjudication: dict[str, dict[str, Any]] = {}
    if args.adjudication:
        adjudication = validate_reviews(args.adjudication, disagreements)
    selection = {row["pair_id"]: row for row in read_jsonl(args.selection)}
    final_rows: list[dict[str, Any]] = []
    for pair_id in sorted(blind_ids):
        selected = selection[pair_id]
        if pair_id in disagreements and pair_id not in adjudication:
            continue
        chosen = adjudication.get(pair_id, a[pair_id])
        final_rows.append({
            "pair_id": pair_id, "query_id": selected["query_id"], "chunk_id": selected["chunk_id"],
            "label": chosen["label"], "reason": chosen["reason"], "evidence": chosen["evidence"],
            "confidence": chosen["confidence"], "label_a": a[pair_id]["label"], "label_b": b[pair_id]["label"],
            "adjudicated": pair_id in adjudication, "provenance": "agent_reviewed",
            "selection_reasons": selected["selection_reasons"],
            "inclusion_probability": selected["inclusion_probability"],
        })
    write_jsonl(args.output, final_rows)
    hybrid_path = args.hybrid_qrels
    if hybrid_path:
        reviewed = {(row["query_id"], row["chunk_id"]): row for row in final_rows}
        hybrid_rows = []
        for original in read_jsonl(args.rule_assisted_qrels):
            review = reviewed.get((original["query_id"], original["chunk_id"]))
            if review is None:
                hybrid_rows.append({**original, "review_status": "rule_assisted"})
                continue
            hybrid_rows.append({
                **original, "relevance": review["label"], "label_reason": review["reason"],
                "evidence_span": review["evidence"], "confidence": review["confidence"],
                "review_status": "agent_reviewed", "review_pair_id": review["pair_id"],
                "review_label_a": review["label_a"], "review_label_b": review["label_b"],
                "review_adjudicated": review["adjudicated"],
                "provenance": "agent_reviewed_silver; independent A/B with adjudication when required",
            })
        write_jsonl(hybrid_path, hybrid_rows)
    labels_a = [a[pair_id]["label"] for pair_id in sorted(blind_ids)]
    labels_b = [b[pair_id]["label"] for pair_id in sorted(blind_ids)]
    payload = {
        "schema_version": 1,
        "status": "complete" if len(final_rows) == len(blind) else "incomplete",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "rubric": "ordinal relevance: 2 direct/core, 1 useful supplement, 0 irrelevant/unsupported/distractor",
        "batch_input": str(args.blind.as_posix()), "batch_input_sha256": digest(args.blind),
        "review_a": {"path": str(args.review_a.as_posix()), "sha256": digest(args.review_a), "task_path": args.task_a, "model": args.model_a, "rubric_version": "semantic-direct-support-v1"},
        "review_b": {"path": str(args.review_b.as_posix()), "sha256": digest(args.review_b), "task_path": args.task_b, "model": args.model_b, "rubric_version": "counterfactual-sufficiency-v1"},
        "adjudication": None if not args.adjudication else {"path": str(args.adjudication.as_posix()), "sha256": digest(args.adjudication), "task_path": args.task_adjudicator, "model": args.model_adjudicator, "rubric_version": "adjudicator-v1"},
        "rows_expected": len(blind), "rows_double_reviewed": len(blind), "rows_finalized": len(final_rows),
        "disagreements": len(disagreements), "agreement_rate": round(1 - len(disagreements) / len(blind), 6),
        "gwet_ac2_ordinal": gwet_ac2(labels_a, labels_b),
        "label_a_distribution": dict(Counter(labels_a)), "label_b_distribution": dict(Counter(labels_b)),
        "output": str(args.output.as_posix()), "output_sha256": digest(args.output),
        "hybrid_qrels": None if not hybrid_path else {"path": str(hybrid_path.as_posix()), "sha256": digest(hybrid_path), "rows": 73200},
        "coverage": {"selected_review_population": 3204, "double_reviewed": len(blind), "rate": round(len(blind) / 3204, 8)},
        "blindness_scope": "programmatic blindness on a shared filesystem; not physical or cryptographic isolation",
        "overall_provenance": "hybrid agent-reviewed silver; unreviewed q2 rows remain rule_assisted",
    }
    args.manifest.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser()
    base = ROOT / "tests/fixtures/agent_review"
    parser.add_argument("--blind", type=Path, default=base / "rag500-agent-review-batch-001-blind.jsonl")
    parser.add_argument("--selection", type=Path, default=base / "rag500-agent-review-selection.jsonl")
    parser.add_argument("--review-a", type=Path, default=base / "rag500-agent-review-batch-001-a.jsonl")
    parser.add_argument("--review-b", type=Path, default=base / "rag500-agent-review-batch-001-b.jsonl")
    parser.add_argument("--adjudication", type=Path)
    parser.add_argument("--emit-adjudication-blind", type=Path, default=base / "rag500-agent-review-batch-001-adjudication-blind.jsonl")
    parser.add_argument("--output", type=Path, default=base / "rag500-agent-review-batch-001-merged.jsonl")
    parser.add_argument("--manifest", type=Path, default=base / "rag500-agent-review-batch-001-run.json")
    parser.add_argument("--rule-assisted-qrels", type=Path, default=ROOT / "tests/fixtures/rag_qrels_500_q2_full.jsonl.gz")
    parser.add_argument("--hybrid-qrels", type=Path, default=base / "rag_qrels_500_q2_hybrid_review.jsonl.gz")
    parser.add_argument("--task-a", required=True); parser.add_argument("--task-b", required=True)
    parser.add_argument("--model-a", default="gpt-5.6-sol"); parser.add_argument("--model-b", default="gpt-5.6-sol")
    parser.add_argument("--task-adjudicator"); parser.add_argument("--model-adjudicator", default="gpt-5.6-sol")
    args = parser.parse_args()
    print(json.dumps(merge(args), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
