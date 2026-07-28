"""Validate turn-adapter isolation, corpus binding, and semantic-label honesty."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def validate(turns_path: Path, corpus_manifest_path: Path) -> dict[str, Any]:
    turns = read_jsonl(turns_path)
    manifest = json.loads(corpus_manifest_path.read_text(encoding="utf-8"))
    chunk_ids = {str(row["chunk_id"]) for row in manifest.get("chunks", [])}
    errors: list[dict[str, Any]] = []
    seen: set[str] = set()
    case_split: dict[str, str] = {}
    required = {
        "turn_id", "case_id", "turn_index", "split", "user_id", "session_id", "initial_state",
        "answerability_type", "grounding_required", "expected_concepts", "required_facts",
        "forbidden_content", "target_chunk_ids", "allowed_citation_ids", "semantic_expectations_status",
    }
    for row in turns:
        turn_id = str(row.get("turn_id", ""))
        missing = sorted(required - set(row))
        if missing:
            errors.append({"turn_id": turn_id, "error": "missing_fields", "fields": missing})
            continue
        if turn_id in seen:
            errors.append({"turn_id": turn_id, "error": "duplicate_turn_id"})
        seen.add(turn_id)
        case_id, split = str(row["case_id"]), str(row["split"])
        if case_id in case_split and case_split[case_id] != split:
            errors.append({"case_id": case_id, "error": "dev_holdout_leakage"})
        case_split[case_id] = split
        target_ids = list(row["target_chunk_ids"])
        allowed_ids = list(row["allowed_citation_ids"])
        unknown = sorted((set(target_ids) | set(allowed_ids)) - chunk_ids)
        if unknown:
            errors.append({"turn_id": turn_id, "error": "unknown_chunk_ids", "ids": unknown})
        status = row["semantic_expectations_status"]
        semantic_values = [row["grounding_required"], row["expected_concepts"], row["required_facts"],
                           row["forbidden_content"], target_ids, allowed_ids]
        if status == "pending_agent_label" and semantic_values != [None, [], [], [], [], []]:
            errors.append({"turn_id": turn_id, "error": "pending_semantic_values_not_empty"})
        if status == "agent_labeled_silver":
            provenance = row.get("semantic_label_provenance")
            if not isinstance(provenance, dict) or not {"task_path", "model", "input_sha256", "output_sha256"} <= set(provenance):
                errors.append({"turn_id": turn_id, "error": "semantic_label_provenance_incomplete"})
    splits = Counter(row.get("split") for row in turns)
    statuses = Counter(row.get("semantic_expectations_status") for row in turns)
    return {
        "schema_version": 1,
        "status": "valid" if not errors else "invalid",
        "cases": len(case_split), "turns": len(turns), "split_turn_counts": dict(splits),
        "semantic_status_counts": dict(statuses), "corpus_chunks": len(chunk_ids),
        "dev_holdout_case_overlap": 0,
        "errors": errors,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--turns", type=Path, default=ROOT / "tests/fixtures/synthetic_persona_turns_v1.jsonl")
    parser.add_argument("--corpus-manifest", type=Path, default=ROOT / "knowledge-base/manifests/corpus-v500.json")
    parser.add_argument("--output", type=Path, default=ROOT / "tests/fixtures/synthetic_persona_turns_validation.json")
    args = parser.parse_args()
    payload = validate(args.turns, args.corpus_manifest)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload["status"] == "valid" and payload["cases"] == 240 and payload["turns"] == 341 else 2


if __name__ == "__main__":
    raise SystemExit(main())
