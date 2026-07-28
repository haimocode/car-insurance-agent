"""Fail-closed validation for completed Persona target adjudications.

This module validates identities, provenance and annotation structure only.  It
does not select chunks, infer labels, or modify either the blind pack or the
completed adjudication file.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BLIND = ROOT / "tests/fixtures/synthetic_persona_target_adjudication_blind_v2.jsonl"
EXPECTED_REAL_TURNS = 334
RUBRIC_VERSION = "persona-target-minimal-sufficient-v2"
SEMANTIC_LIST_FIELDS = (
    "expected_concepts", "required_facts", "forbidden_content",
    "target_chunk_ids", "allowed_citation_ids",
)
MOJIBAKE = re.compile(r"(?:\ufffd|锟斤拷|Ã.|â€|æ[\x80-\xff]|\?{3,})")
SHA256 = re.compile(r"[0-9a-f]{64}")


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_jsonl_utf8(path: Path) -> list[dict[str, Any]]:
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff", b"\xef\xbb\xbf")):
        raise ValueError("utf8_bom_not_allowed")
    text = raw.decode("utf-8", errors="strict")
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid_json_line:{line_number}") from exc
        if not isinstance(row, dict):
            raise ValueError(f"row_not_object:{line_number}")
        rows.append(row)
    return rows


def _error(errors: list[dict[str, Any]], code: str, *, turn_id: str = "", field: str = "") -> None:
    item: dict[str, Any] = {"error": code}
    if turn_id:
        item["turn_id"] = turn_id
    if field:
        item["field"] = field
    errors.append(item)


def _string_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) and bool(item.strip()) for item in value)


def _has_mojibake(value: Any) -> bool:
    return bool(MOJIBAKE.search(json.dumps(value, ensure_ascii=False, sort_keys=True)))


def validate_completed_adjudication(
    blind_path: Path,
    completed_path: Path,
    *,
    expected_model: str,
    expected_task_path: str,
    expected_count: int | None = EXPECTED_REAL_TURNS,
) -> list[dict[str, Any]]:
    """Return all structural errors; an empty list is the only passing result."""
    errors: list[dict[str, Any]] = []
    try:
        blind_rows = load_jsonl_utf8(blind_path)
        completed_rows = load_jsonl_utf8(completed_path)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return [{"error": "input_parse_failed", "detail": str(exc)[:160]}]

    if expected_count is not None and len(blind_rows) != expected_count:
        _error(errors, "blind_expected_count_mismatch")
    blind_by_id: dict[str, dict[str, Any]] = {}
    for row in blind_rows:
        turn_id = str(row.get("turn_id") or "")
        if not turn_id or turn_id in blind_by_id:
            _error(errors, "blind_turn_id_invalid", turn_id=turn_id)
            continue
        blind_by_id[turn_id] = row
    completed_by_id: dict[str, dict[str, Any]] = {}
    for row in completed_rows:
        turn_id = str(row.get("turn_id") or "")
        if not turn_id or turn_id in completed_by_id:
            _error(errors, "completed_turn_id_invalid", turn_id=turn_id)
            continue
        completed_by_id[turn_id] = row

    missing = sorted(set(blind_by_id) - set(completed_by_id))
    extra = sorted(set(completed_by_id) - set(blind_by_id))
    for turn_id in missing:
        _error(errors, "adjudication_missing", turn_id=turn_id)
    for turn_id in extra:
        _error(errors, "adjudication_unexpected", turn_id=turn_id)

    blind_hash = file_sha256(blind_path)
    for turn_id in sorted(set(blind_by_id) & set(completed_by_id)):
        blind = blind_by_id[turn_id]
        row = completed_by_id[turn_id]
        if _has_mojibake(row):
            _error(errors, "mojibake_detected", turn_id=turn_id)
        if row.get("status") != "completed":
            _error(errors, "status_not_completed", turn_id=turn_id, field="status")
        if any("pending" in str(value).lower() for value in row.values()):
            _error(errors, "pending_value_forbidden", turn_id=turn_id)
        if not isinstance(row.get("grounding_required"), bool):
            _error(errors, "semantic_field_type_invalid", turn_id=turn_id, field="grounding_required")
        for field in SEMANTIC_LIST_FIELDS:
            if not _string_list(row.get(field)):
                _error(errors, "semantic_field_type_invalid", turn_id=turn_id, field=field)
        rationale = row.get("rationale")
        if not isinstance(rationale, str) or not rationale.strip():
            _error(errors, "rationale_missing", turn_id=turn_id, field="rationale")
        confidence = row.get("confidence")
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= float(confidence) <= 1:
            _error(errors, "confidence_invalid", turn_id=turn_id, field="confidence")

        candidates = {
            str(item.get("chunk_id")) for item in blind.get("candidate_chunks", [])
            if isinstance(item, dict) and item.get("chunk_id")
        }
        target = set(map(str, row.get("target_chunk_ids", []))) if isinstance(row.get("target_chunk_ids"), list) else set()
        allowed = set(map(str, row.get("allowed_citation_ids", []))) if isinstance(row.get("allowed_citation_ids"), list) else set()
        if not target <= candidates:
            _error(errors, "target_chunk_not_candidate", turn_id=turn_id, field="target_chunk_ids")
        if not allowed <= candidates:
            _error(errors, "allowed_chunk_not_candidate", turn_id=turn_id, field="allowed_citation_ids")
        if not target <= allowed:
            _error(errors, "target_not_subset_of_allowed", turn_id=turn_id)
        if isinstance(row.get("grounding_required"), bool) and row["grounding_required"] != bool(target):
            _error(errors, "grounding_target_inconsistent", turn_id=turn_id)

        binding = row.get("corpus_binding") if isinstance(row.get("corpus_binding"), dict) else {}
        blind_binding = blind.get("corpus_binding") if isinstance(blind.get("corpus_binding"), dict) else {}
        required_binding = (
            "manifest", "corpus_version", "chunk_count", "chunk_manifest_sha256", "corpus_manifest_sha256",
        )
        if any(binding.get(key) != blind_binding.get(key) for key in required_binding):
            _error(errors, "corpus_binding_mismatch", turn_id=turn_id, field="corpus_binding")
        if not SHA256.fullmatch(str(binding.get("chunk_manifest_sha256") or "")):
            _error(errors, "chunk_manifest_hash_invalid", turn_id=turn_id)

        provenance = row.get("provenance") if isinstance(row.get("provenance"), dict) else {}
        expected_provenance = {
            "type": "third_party_adjudication",
            "model": expected_model,
            "task_path": expected_task_path,
            "blind_pack_sha256": blind_hash,
            "rubric_version": RUBRIC_VERSION,
        }
        for field, expected in expected_provenance.items():
            if provenance.get(field) != expected:
                _error(errors, "provenance_mismatch", turn_id=turn_id, field=field)
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--blind", type=Path, default=DEFAULT_BLIND)
    parser.add_argument("--completed", type=Path, required=True)
    parser.add_argument("--expected-model", required=True)
    parser.add_argument("--expected-task-path", required=True)
    parser.add_argument("--expected-count", type=int, default=EXPECTED_REAL_TURNS)
    args = parser.parse_args()
    errors = validate_completed_adjudication(
        args.blind, args.completed, expected_model=args.expected_model,
        expected_task_path=args.expected_task_path, expected_count=args.expected_count,
    )
    payload = {
        "status": "passed" if not errors else "failed",
        "blind": str(args.blind), "completed": str(args.completed),
        "blind_sha256": file_sha256(args.blind) if args.blind.is_file() else None,
        "completed_sha256": file_sha256(args.completed) if args.completed.is_file() else None,
        "expected_count": args.expected_count, "error_count": len(errors), "errors": errors[:100],
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if not errors else 2


if __name__ == "__main__":
    raise SystemExit(main())
