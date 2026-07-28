"""Mechanically merge independent Top-20 hard-negative reviews into qrels.

The script validates review coverage and provenance, then replaces only the
reviewed ``(query_id, chunk_id)`` rows.  It never infers relevance labels.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import tempfile
from copy import deepcopy
from pathlib import Path
from typing import Any


EXPECTED_QUERY_IDS = tuple(f"RAG500-Q2-{number:03d}" for number in range(116, 131))
RELEVANCE = {0, 1, 2}
RUBRIC_VERSION = "hard-negative-top20-independent-review-v1"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("json_root_not_object")
    return value


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as stream:
        rows = [json.loads(line) for line in stream if line.strip()]
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError("jsonl_row_not_object")
    return rows


def validate_and_merge(
    qrels: list[dict[str, Any]], review: list[dict[str, Any]], ranking: dict[str, Any],
    *, expected_model: str, expected_task_path: str, ranking_sha256: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    results = {
        str(row.get("query_id")): row for row in ranking.get("results", [])
        if isinstance(row, dict) and row.get("category") == "hard_negative"
    }
    if set(results) != set(EXPECTED_QUERY_IDS):
        raise ValueError("hard_negative_query_set_mismatch")
    expected_pairs: set[tuple[str, str]] = set()
    for query_id in EXPECTED_QUERY_IDS:
        ranked = results[query_id].get("ranked_chunk_ids")
        if not isinstance(ranked, list) or len(ranked) < 20 or len(set(map(str, ranked[:20]))) != 20:
            raise ValueError(f"ranking_top20_invalid:{query_id}")
        expected_pairs.update((query_id, str(chunk_id)) for chunk_id in ranked[:20])

    review_by_pair: dict[tuple[str, str], dict[str, Any]] = {}
    for row in review:
        query_id, chunk_id = str(row.get("query_id") or ""), str(row.get("chunk_id") or "")
        pair = (query_id, chunk_id)
        if pair in review_by_pair:
            raise ValueError(f"duplicate_review_pair:{query_id}/{chunk_id}")
        if pair not in expected_pairs:
            raise ValueError(f"unexpected_review_pair:{query_id}/{chunk_id}")
        relevance = row.get("relevance")
        if isinstance(relevance, bool) or relevance not in RELEVANCE:
            raise ValueError(f"review_relevance_invalid:{query_id}/{chunk_id}")
        rationale = row.get("rationale")
        if not isinstance(rationale, str) or not rationale.strip():
            raise ValueError(f"review_rationale_missing:{query_id}/{chunk_id}")
        confidence = row.get("confidence")
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= float(confidence) <= 1:
            raise ValueError(f"review_confidence_invalid:{query_id}/{chunk_id}")
        provenance = row.get("provenance") if isinstance(row.get("provenance"), dict) else {}
        expected_provenance = {
            "type": "independent_hard_negative_review", "model": expected_model,
            "task_path": expected_task_path, "ranking_result_sha256": ranking_sha256,
            "rubric_version": RUBRIC_VERSION,
        }
        if any(provenance.get(key) != value for key, value in expected_provenance.items()):
            raise ValueError(f"review_provenance_mismatch:{query_id}/{chunk_id}")
        review_by_pair[pair] = row
    missing = expected_pairs - set(review_by_pair)
    if missing:
        query_id, chunk_id = sorted(missing)[0]
        raise ValueError(f"review_top20_incomplete:{query_id}/{chunk_id}")

    qrel_by_pair: dict[tuple[str, str], dict[str, Any]] = {}
    query_counts: dict[str, int] = {}
    for row in qrels:
        pair = (str(row.get("query_id") or ""), str(row.get("chunk_id") or ""))
        if not all(pair) or pair in qrel_by_pair:
            raise ValueError(f"qrel_identity_invalid:{pair[0]}/{pair[1]}")
        qrel_by_pair[pair] = row
        query_counts[pair[0]] = query_counts.get(pair[0], 0) + 1
    if not expected_pairs <= set(qrel_by_pair):
        raise ValueError("reviewed_pair_missing_from_qrels")
    cardinalities = set(query_counts.values())
    if len(cardinalities) != 1:
        raise ValueError("qrels_not_exhaustive")

    merged = deepcopy(qrels)
    replaced = 0
    for row in merged:
        pair = (str(row.get("query_id")), str(row.get("chunk_id")))
        selected = review_by_pair.get(pair)
        if selected is None:
            continue
        for field in ("corpus_version", "chunk_manifest_sha256", "query_set_sha256"):
            if selected.get(field) != row.get(field):
                raise ValueError(f"review_binding_mismatch:{pair[0]}/{pair[1]}:{field}")
        row.update({
            "relevance": int(selected["relevance"]),
            "label_reason": str(selected["rationale"]).strip(),
            "confidence": float(selected["confidence"]),
            "review_status": "independent_hard_negative_review",
            "adjudicated": True,
            "adjudication_method": "independent_model_review",
            "provenance": "independent_hard_negative_review",
            "review_provenance": deepcopy(selected["provenance"]),
        })
        replaced += 1
    if replaced != len(expected_pairs):
        raise ValueError("replacement_count_mismatch")
    summary = {
        "expected_query_ids": list(EXPECTED_QUERY_IDS), "reviewed_queries": 15,
        "reviewed_pairs": len(expected_pairs), "qrel_rows": len(qrels),
        "chunks_per_query": next(iter(cardinalities)),
        "non_reviewed_rows_preserved": len(qrels) - replaced,
    }
    return merged, summary


def write_jsonl_atomic(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    suffix = ".jsonl.gz" if path.suffix == ".gz" else ".jsonl"
    handle, temporary_name = tempfile.mkstemp(prefix=f".{path.stem}.", suffix=suffix, dir=path.parent)
    os.close(handle)
    temporary = Path(temporary_name)
    try:
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(temporary, "wt", encoding="utf-8", newline="\n") as stream:
            for row in rows:
                stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--qrels", type=Path, required=True)
    parser.add_argument("--review", type=Path, required=True)
    parser.add_argument("--ranking-result", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--manifest-output", type=Path, required=True)
    parser.add_argument("--expected-model", required=True)
    parser.add_argument("--expected-task-path", required=True)
    args = parser.parse_args()
    if args.output.resolve() == args.qrels.resolve():
        raise SystemExit("output must be a new versioned file")
    ranking_sha = digest(args.ranking_result)
    merged, summary = validate_and_merge(
        load_jsonl(args.qrels), load_jsonl(args.review), load_json(args.ranking_result),
        expected_model=args.expected_model, expected_task_path=args.expected_task_path,
        ranking_sha256=ranking_sha,
    )
    write_jsonl_atomic(args.output, merged)
    manifest = {
        "schema_version": 1, "status": "complete", "operation": "mechanical_review_merge_only",
        "input_qrels": {"path": args.qrels.as_posix(), "sha256": digest(args.qrels)},
        "review": {"path": args.review.as_posix(), "sha256": digest(args.review),
                   "model": args.expected_model, "task_path": args.expected_task_path,
                   "rubric_version": RUBRIC_VERSION},
        "ranking_result": {"path": args.ranking_result.as_posix(), "sha256": ranking_sha},
        "output_qrels": {"path": args.output.as_posix(), "sha256": digest(args.output)},
        **summary,
    }
    args.manifest_output.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
