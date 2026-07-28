"""Mechanically resolve Persona label A/B agreements and adjudications."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from scripts.validate_persona_target_adjudication import (
    DEFAULT_BLIND, SEMANTIC_LIST_FIELDS, load_jsonl_utf8, validate_completed_adjudication,
)
from scripts.validate_persona_supplemental_adjudication import validate_supplemental


SEMANTIC_FIELDS = ("grounding_required", *SEMANTIC_LIST_FIELDS)
EVIDENCE_FIELDS = ("grounding_required", "target_chunk_ids", "allowed_citation_ids")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _by_id(rows: list[dict[str, Any]], name: str) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        turn_id = str(row.get("turn_id") or "")
        if not turn_id or turn_id in result:
            raise ValueError(f"{name}_turn_identity_invalid:{turn_id}")
        result[turn_id] = row
    return result


def _semantic(row: dict[str, Any], turn_id: str) -> dict[str, Any]:
    if not isinstance(row.get("grounding_required"), bool):
        raise ValueError(f"semantic_type_invalid:{turn_id}:grounding_required")
    result: dict[str, Any] = {"grounding_required": row["grounding_required"]}
    for field in SEMANTIC_LIST_FIELDS:
        value = row.get(field)
        if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
            raise ValueError(f"semantic_type_invalid:{turn_id}:{field}")
        result[field] = list(value)
    if not set(result["target_chunk_ids"]) <= set(result["allowed_citation_ids"]):
        raise ValueError(f"target_not_subset_of_allowed:{turn_id}")
    if result["grounding_required"] != bool(result["target_chunk_ids"]):
        raise ValueError(f"grounding_target_inconsistent:{turn_id}")
    return result


def merge_labels(
    labels_a: list[dict[str, Any]], labels_b: list[dict[str, Any]],
    completed: list[dict[str, Any]], supplemental: list[dict[str, Any]], adapter: list[dict[str, Any]],
    *, expected_total: int = 341, expected_disagreements: int = 334,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    a, b = _by_id(labels_a, "labels_a"), _by_id(labels_b, "labels_b")
    adjudicated, supplemental_by_id, turns = (
        _by_id(completed, "completed"), _by_id(supplemental, "supplemental"), _by_id(adapter, "adapter")
    )
    expected_ids = set(turns)
    if len(turns) != expected_total or set(a) != expected_ids or set(b) != expected_ids:
        raise ValueError("label_adapter_coverage_mismatch")
    evidence_agreements, disagreements = set(), set()
    semantic_a: dict[str, dict[str, Any]] = {}
    semantic_b: dict[str, dict[str, Any]] = {}
    for turn_id in expected_ids:
        semantic_a[turn_id] = _semantic(a[turn_id], turn_id)
        semantic_b[turn_id] = _semantic(b[turn_id], turn_id)
        same_evidence = all(semantic_a[turn_id][field] == semantic_b[turn_id][field] for field in EVIDENCE_FIELDS)
        (evidence_agreements if same_evidence else disagreements).add(turn_id)
    if len(disagreements) != expected_disagreements or len(evidence_agreements) != expected_total - expected_disagreements:
        raise ValueError("agreement_partition_mismatch")
    if set(adjudicated) != disagreements:
        raise ValueError("adjudication_partition_mismatch")
    if set(supplemental_by_id) != evidence_agreements:
        raise ValueError("supplemental_partition_mismatch")

    output: list[dict[str, Any]] = []
    for turn in adapter:
        turn_id = str(turn["turn_id"])
        if turn_id in evidence_agreements:
            selected = _semantic(supplemental_by_id[turn_id], turn_id)
            provenance = {
                "resolution": "validated_supplemental_third_party_adjudication",
                "adjudication": supplemental_by_id[turn_id].get("provenance"),
            }
        else:
            selected = _semantic(adjudicated[turn_id], turn_id)
            provenance = {
                "resolution": "validated_third_party_adjudication",
                "adjudication": adjudicated[turn_id].get("provenance"),
            }
        output.append({
            "schema_version": 2, "turn_id": turn_id, **selected,
            "semantic_label_provenance": provenance,
        })
    return output, {
        "turns": len(output), "agreed_evidence_semantic_disputes": len(evidence_agreements),
        "adjudicated_disagreements": len(disagreements),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--labels-a", type=Path, required=True)
    parser.add_argument("--labels-b", type=Path, required=True)
    parser.add_argument("--completed", type=Path, required=True)
    parser.add_argument("--supplemental-blind", type=Path, required=True)
    parser.add_argument("--supplemental-completed", type=Path, required=True)
    parser.add_argument("--adapter", type=Path, required=True)
    parser.add_argument("--blind", type=Path, default=DEFAULT_BLIND)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--manifest-output", type=Path, required=True)
    parser.add_argument("--expected-model", required=True)
    parser.add_argument("--expected-task-path", required=True)
    parser.add_argument("--supplemental-expected-model", required=True)
    parser.add_argument("--supplemental-expected-task-path", required=True)
    args = parser.parse_args()
    validation_errors = validate_completed_adjudication(
        args.blind, args.completed, expected_model=args.expected_model,
        expected_task_path=args.expected_task_path, expected_count=334,
    )
    if validation_errors:
        raise SystemExit(f"completed adjudication validation failed: {validation_errors[:3]}")
    supplemental_errors = validate_supplemental(
        args.supplemental_blind, args.supplemental_completed,
        expected_model=args.supplemental_expected_model,
        expected_task_path=args.supplemental_expected_task_path,
    )
    if supplemental_errors:
        raise SystemExit(f"supplemental adjudication validation failed: {supplemental_errors[:3]}")
    output, summary = merge_labels(
        load_jsonl_utf8(args.labels_a), load_jsonl_utf8(args.labels_b),
        load_jsonl_utf8(args.completed), load_jsonl_utf8(args.supplemental_completed),
        load_jsonl_utf8(args.adapter),
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary_name = tempfile.mkstemp(prefix=f".{args.output.name}.", suffix=".tmp", dir=args.output.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            for row in output:
                stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary_name, args.output)
    finally:
        if os.path.exists(temporary_name): os.unlink(temporary_name)
    manifest = {
        "schema_version": 2, "status": "complete", "operation": "mechanical_agreement_or_adjudication_selection",
        "inputs": {
            "labels_a_sha256": digest(args.labels_a), "labels_b_sha256": digest(args.labels_b),
            "completed_sha256": digest(args.completed), "adapter_sha256": digest(args.adapter),
            "blind_sha256": digest(args.blind),
            "supplemental_blind_sha256": digest(args.supplemental_blind),
            "supplemental_completed_sha256": digest(args.supplemental_completed),
        },
        "output": {"path": args.output.as_posix(), "sha256": digest(args.output)},
        "adjudicator": {"model": args.expected_model, "task_path": args.expected_task_path},
        "supplemental_adjudicator": {
            "model": args.supplemental_expected_model, "task_path": args.supplemental_expected_task_path,
        },
        **summary,
    }
    args.manifest_output.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
