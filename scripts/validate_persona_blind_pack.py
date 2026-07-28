"""Validate a Persona blind pack without changing or adjudicating its labels."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
MOJIBAKE = re.compile(r"(?:\ufffd|锟斤拷|Ã.|â€|äº|ä¸|å[\x80-\xff]|æ[\x80-\xff])")


def _jsonl(path: Path) -> list[dict[str, Any]]:
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise ValueError("blind_pack_not_utf8")
    text = raw.decode("utf-8", errors="strict")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def validate_blind_pack(path: Path, *, project_root: Path = ROOT) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    rows = _jsonl(path)
    seen: set[str] = set()
    manifests: dict[str, dict[str, Any]] = {}
    for row_number, row in enumerate(rows, start=1):
        turn_id = str(row.get("turn_id") or "")
        if not turn_id or turn_id in seen:
            errors.append({"row": row_number, "turn_id": turn_id, "error": "turn_identity_invalid"})
        seen.add(turn_id)
        serialized = json.dumps(row, ensure_ascii=False)
        if MOJIBAKE.search(serialized):
            errors.append({"row": row_number, "turn_id": turn_id, "error": "mojibake_detected"})
        binding = row.get("corpus_binding") if isinstance(row.get("corpus_binding"), dict) else {}
        manifest_name = str(binding.get("manifest") or "")
        if not manifest_name:
            errors.append({"row": row_number, "turn_id": turn_id, "error": "corpus_manifest_missing"})
            continue
        if manifest_name not in manifests:
            manifest_path = (project_root / manifest_name).resolve()
            if project_root.resolve() not in manifest_path.parents or not manifest_path.is_file():
                errors.append({"row": row_number, "turn_id": turn_id, "error": "corpus_manifest_invalid"})
                continue
            manifests[manifest_name] = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest = manifests[manifest_name]
        if binding.get("chunk_manifest_sha256") != manifest.get("chunk_manifest_sha256"):
            errors.append({"row": row_number, "turn_id": turn_id, "error": "corpus_hash_mismatch"})
        chunks = {str(item.get("chunk_id")): item for item in manifest.get("chunks", []) if isinstance(item, dict)}
        candidates = row.get("candidate_chunks") if isinstance(row.get("candidate_chunks"), list) else []
        for candidate in candidates:
            if not isinstance(candidate, dict):
                errors.append({"row": row_number, "turn_id": turn_id, "error": "candidate_invalid"})
                continue
            chunk_id = str(candidate.get("chunk_id") or "")
            authoritative = chunks.get(chunk_id)
            if authoritative is None:
                errors.append({"row": row_number, "turn_id": turn_id, "chunk_id": chunk_id, "error": "chunk_unknown"})
                continue
            if candidate.get("source_path") != authoritative.get("source_path"):
                errors.append({"row": row_number, "turn_id": turn_id, "chunk_id": chunk_id, "error": "source_mismatch"})
            if candidate.get("chunk_index") != authoritative.get("chunk_index"):
                errors.append({"row": row_number, "turn_id": turn_id, "chunk_id": chunk_id, "error": "chunk_index_mismatch"})
            expected_text_hash = str(authoritative.get("text_sha256") or "")
            candidate_text = candidate.get("text")
            if expected_text_hash:
                if not isinstance(candidate_text, str):
                    errors.append({
                        "row": row_number, "turn_id": turn_id, "chunk_id": chunk_id,
                        "error": "candidate_text_missing",
                    })
                elif hashlib.sha256(candidate_text.encode("utf-8")).hexdigest() != expected_text_hash:
                    errors.append({
                        "row": row_number, "turn_id": turn_id, "chunk_id": chunk_id,
                        "error": "candidate_text_hash_mismatch",
                    })
        contract = row.get("annotation_contract") if isinstance(row.get("annotation_contract"), dict) else {}
        if "minimal sufficient" not in str(contract.get("target_chunk_ids", "")):
            errors.append({"row": row_number, "turn_id": turn_id, "error": "minimal_target_contract_missing"})
        if "acceptable citation" not in str(contract.get("allowed_citation_ids", "")):
            errors.append({"row": row_number, "turn_id": turn_id, "error": "citation_superset_contract_missing"})
        target = set(map(str, row.get("target_chunk_ids", []))) if isinstance(row.get("target_chunk_ids"), list) else set()
        allowed = set(map(str, row.get("allowed_citation_ids", []))) if isinstance(row.get("allowed_citation_ids"), list) else set()
        if allowed and not target <= allowed:
            errors.append({"row": row_number, "turn_id": turn_id, "error": "target_not_subset_of_allowed"})
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    args = parser.parse_args()
    errors = validate_blind_pack(args.input)
    payload = {
        "status": "passed" if not errors else "failed", "rows": len(_jsonl(args.input)),
        "sha256": hashlib.sha256(args.input.read_bytes()).hexdigest(), "errors": errors[:100],
        "error_count": len(errors),
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if not errors else 2


if __name__ == "__main__":
    raise SystemExit(main())
