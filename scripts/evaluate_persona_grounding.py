"""Evaluate Persona retrieval/citation identity metrics without semantic judging."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def validate_inputs(
    labels: list[dict[str, Any]], responses: list[dict[str, Any]], *,
    labels_sha256: str, labels_manifest: dict[str, Any], corpus_manifest: dict[str, Any],
    expected_turns: int = 341,
) -> None:
    def indexed(rows: list[dict[str, Any]], name: str) -> dict[str, dict[str, Any]]:
        result: dict[str, dict[str, Any]] = {}
        for row in rows:
            turn_id = str(row.get("turn_id") or "")
            if not turn_id or turn_id in result:
                raise ValueError(f"{name}_turn_identity_invalid:{turn_id}")
            result[turn_id] = row
        return result

    label_by_id, response_by_id = indexed(labels, "label"), indexed(responses, "response")
    if len(label_by_id) != expected_turns or set(label_by_id) != set(response_by_id):
        raise ValueError("turn_coverage_mismatch")
    output_binding = labels_manifest.get("output") if isinstance(labels_manifest.get("output"), dict) else {}
    if output_binding.get("sha256") != labels_sha256 or labels_manifest.get("turns") != expected_turns:
        raise ValueError("label_manifest_binding_mismatch")
    split_counts = {"dev": 0, "frozen_holdout": 0}
    corpus_ids = {str(row.get("chunk_id")) for row in corpus_manifest.get("chunks", []) if isinstance(row, dict)}
    if not corpus_ids:
        raise ValueError("corpus_manifest_empty")
    for turn_id, label in label_by_id.items():
        target, allowed = label.get("target_chunk_ids"), label.get("allowed_citation_ids")
        if not isinstance(label.get("grounding_required"), bool) or not isinstance(target, list) or not isinstance(allowed, list):
            raise ValueError(f"label_type_invalid:{turn_id}")
        if any(not isinstance(item, str) or not item for item in [*target, *allowed]):
            raise ValueError(f"label_type_invalid:{turn_id}")
        if not set(target) <= set(allowed) or label["grounding_required"] != bool(target):
            raise ValueError(f"label_grounding_contract_invalid:{turn_id}")
        if not set(allowed) <= corpus_ids:
            raise ValueError(f"label_corpus_binding_invalid:{turn_id}")
        response = response_by_id[turn_id]
        split = str(response.get("split") or "")
        if split not in split_counts:
            raise ValueError(f"response_split_invalid:{turn_id}")
        split_counts[split] += 1
        for field in ("retrieved_evidence_ids", "citation_ids"):
            values = response.get(field)
            if not isinstance(values, list) or any(not isinstance(item, str) or not item for item in values):
                raise ValueError(f"response_identity_type_invalid:{turn_id}:{field}")
            if not set(values) <= corpus_ids:
                raise ValueError(f"response_corpus_binding_invalid:{turn_id}:{field}")
    if expected_turns == 341 and split_counts != {"dev": 231, "frozen_holdout": 110}:
        raise ValueError("response_split_count_mismatch")


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 6) if values else None


def summarize(rows: list[tuple[dict[str, Any], dict[str, Any]]]) -> dict[str, Any]:
    grounding = [(label, response) for label, response in rows if label["grounding_required"]]
    non_grounding = [(label, response) for label, response in rows if not label["grounding_required"]]
    retrieval_recall, retrieval_precision, citation_precision, citation_recall = [], [], [], []
    unknown_count = citation_count = duplicate_turns = unknown_turns = 0
    for label, response in grounding:
        target, allowed = set(label["target_chunk_ids"]), set(label["allowed_citation_ids"])
        retrieved = list(response["retrieved_evidence_ids"])[:5]
        retrieved_unique = set(retrieved)
        citations = list(response["citation_ids"])
        citation_unique = set(citations)
        retrieval_recall.append(len(retrieved_unique & target) / len(target))
        retrieval_precision.append(len(retrieved_unique & target) / 5)
        citation_precision.append(len(citation_unique & allowed) / len(citation_unique) if citation_unique else 0.0)
        citation_recall.append(len(citation_unique & target) / len(target))
        unknown = [item for item in citations if item not in set(response["retrieved_evidence_ids"])]
        citation_count += len(citations)
        unknown_count += len(unknown)
        unknown_turns += bool(unknown)
        duplicate_turns += len(citations) != len(citation_unique)
    leakage_turns = sum(bool(response["citation_ids"]) for _, response in non_grounding)
    leakage_citations = sum(len(response["citation_ids"]) for _, response in non_grounding)
    eligible = len(grounding)
    return {
        "turns": len(rows), "grounding_eligible_turns": eligible,
        "retrieval_recall_at_5": _mean(retrieval_recall),
        "retrieval_precision_at_5": _mean(retrieval_precision),
        "citation_precision": _mean(citation_precision), "citation_recall": _mean(citation_recall),
        "unknown_citation_occurrence_rate": round(unknown_count / citation_count, 6) if citation_count else 0.0,
        "unknown_citation_turn_rate": round(unknown_turns / eligible, 6) if eligible else 0.0,
        "duplicate_citation_turn_rate": round(duplicate_turns / eligible, 6) if eligible else 0.0,
        "non_grounding_turns": len(non_grounding), "non_grounding_citation_leakage_turns": leakage_turns,
        "non_grounding_citation_leakage_rate": round(leakage_turns / len(non_grounding), 6) if non_grounding else 0.0,
        "non_grounding_citation_count": leakage_citations,
        "citation_entailment": None, "citation_entailment_eligible_turns": 0,
        "citation_entailment_status": "not_evaluated_requires_separate_semantic_claim_judge",
    }


def evaluate(
    labels: list[dict[str, Any]], responses: list[dict[str, Any]], *, labels_sha256: str,
    responses_sha256: str, labels_manifest: dict[str, Any], corpus_manifest: dict[str, Any],
    labels_manifest_sha256: str, corpus_manifest_sha256: str, expected_turns: int = 341,
) -> dict[str, Any]:
    validate_inputs(
        labels, responses, labels_sha256=labels_sha256, labels_manifest=labels_manifest,
        corpus_manifest=corpus_manifest, expected_turns=expected_turns,
    )
    labels_by_id = {row["turn_id"]: row for row in labels}
    joined = [(labels_by_id[row["turn_id"]], row) for row in responses]
    return {
        "schema_version": 1, "mode": "offline_identity_grounding_evaluation",
        "provenance": {
            "final_labels_sha256": labels_sha256, "frozen_responses_sha256": responses_sha256,
            "labels_manifest_sha256": labels_manifest_sha256,
            "corpus_manifest_sha256": corpus_manifest_sha256,
            "semantic_correctness_judged": False,
        },
        "overall": summarize(joined),
        "by_split": {
            "dev": summarize([pair for pair in joined if pair[1]["split"] == "dev"]),
            "holdout": summarize([pair for pair in joined if pair[1]["split"] == "frozen_holdout"]),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--responses", type=Path, required=True)
    parser.add_argument("--labels-manifest", type=Path, required=True)
    parser.add_argument("--corpus-manifest", type=Path, default=ROOT / "knowledge-base/manifests/corpus-v500.json")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    payload = evaluate(
        load_jsonl(args.labels), load_jsonl(args.responses), labels_sha256=digest(args.labels),
        responses_sha256=digest(args.responses),
        labels_manifest=json.loads(args.labels_manifest.read_text(encoding="utf-8")),
        corpus_manifest=json.loads(args.corpus_manifest.read_text(encoding="utf-8")),
        labels_manifest_sha256=digest(args.labels_manifest), corpus_manifest_sha256=digest(args.corpus_manifest),
    )
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": "complete", "output": str(args.output)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
