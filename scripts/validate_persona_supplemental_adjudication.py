"""Fail-closed validation for the seven-row Persona supplemental review."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from scripts.build_persona_supplemental_blind_pack import AGREED_FIELDS, DISPUTED_FIELDS, EXPECTED_ROWS, ROOT, by_id, load_rows
from scripts.validate_persona_target_adjudication import MOJIBAKE


RUBRIC_VERSION = "persona-target-supplemental-semantic-v1"


def validate_supplemental(
    blind_path: Path, completed_path: Path, *, expected_model: str, expected_task_path: str,
    expected_count: int = EXPECTED_ROWS, project_root: Path = ROOT,
) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    try:
        blind_rows, completed_rows = load_rows(blind_path), load_rows(completed_path)
        blind, completed = by_id(blind_rows), by_id(completed_rows)
    except (OSError, UnicodeError, ValueError) as exc:
        return [{"error": "input_parse_failed", "detail": str(exc)[:120]}]
    if len(blind) != expected_count or set(blind) != set(completed):
        errors.append({"error": "supplemental_coverage_mismatch"})
        return errors
    blind_hash = hashlib.sha256(blind_path.read_bytes()).hexdigest()
    for turn_id, item in blind.items():
        proposals = item.get("semantic_proposals")
        if not isinstance(proposals, list) or len(proposals) != 2 or {p.get("proposal_id") for p in proposals if isinstance(p, dict)} != {"proposal_1", "proposal_2"}:
            errors.append({"turn_id": turn_id, "error": "blind_proposals_invalid"})
            continue
        for proposal in proposals:
            for field in DISPUTED_FIELDS:
                value = proposal.get(field)
                if not isinstance(value, list) or any(not isinstance(x, str) or not x.strip() for x in value):
                    errors.append({"turn_id": turn_id, "field": field, "error": "blind_proposal_field_invalid"})
        if all(proposals[0].get(field) == proposals[1].get(field) for field in DISPUTED_FIELDS):
            errors.append({"turn_id": turn_id, "error": "blind_field_not_disputed"})
        agreed = item.get("agreed_evidence_fields") if isinstance(item.get("agreed_evidence_fields"), dict) else {}
        if not isinstance(agreed.get("grounding_required"), bool) or any(
            not isinstance(agreed.get(field), list) or any(not isinstance(x, str) or not x for x in agreed.get(field, []))
            for field in ("target_chunk_ids", "allowed_citation_ids")
        ):
            errors.append({"turn_id": turn_id, "error": "blind_agreed_fields_invalid"})
        if not set(map(str, agreed.get("target_chunk_ids", []))) <= set(map(str, agreed.get("allowed_citation_ids", []))):
            errors.append({"turn_id": turn_id, "error": "blind_target_subset_invalid"})
        candidate_ids = {str(row.get("chunk_id")) for row in item.get("candidate_chunks", []) if isinstance(row, dict)}
        if not set(map(str, agreed.get("allowed_citation_ids", []))) <= candidate_ids:
            errors.append({"turn_id": turn_id, "error": "blind_candidate_coverage_invalid"})
        binding = item.get("corpus_binding") if isinstance(item.get("corpus_binding"), dict) else {}
        manifest_path = (project_root / str(binding.get("manifest") or "")).resolve()
        if project_root.resolve() not in manifest_path.parents or not manifest_path.is_file():
            errors.append({"turn_id": turn_id, "error": "blind_manifest_invalid"})
        else:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if binding.get("chunk_manifest_sha256") != manifest.get("chunk_manifest_sha256") or binding.get("corpus_manifest_sha256") != hashlib.sha256(manifest_path.read_bytes()).hexdigest():
                errors.append({"turn_id": turn_id, "error": "blind_corpus_binding_mismatch"})
            identities = {str(x.get("chunk_id")): x for x in manifest.get("chunks", []) if isinstance(x, dict)}
            for candidate in item.get("candidate_chunks", []):
                identity = identities.get(str(candidate.get("chunk_id"))) if isinstance(candidate, dict) else None
                text = str(candidate.get("text") or "") if isinstance(candidate, dict) else ""
                if not identity or candidate.get("source_path") != identity.get("source_path") or candidate.get("chunk_index") != identity.get("chunk_index") or hashlib.sha256(text.encode("utf-8")).hexdigest() != identity.get("text_sha256"):
                    errors.append({"turn_id": turn_id, "error": "blind_candidate_identity_invalid"})

        row = completed[turn_id]
        if row.get("status") != "completed" or MOJIBAKE.search(str(row)):
            errors.append({"turn_id": turn_id, "error": "completed_status_or_text_invalid"})
        for field in DISPUTED_FIELDS:
            value = row.get(field)
            if not isinstance(value, list) or any(not isinstance(x, str) or not x.strip() for x in value):
                errors.append({"turn_id": turn_id, "field": field, "error": "semantic_field_invalid"})
        for field in AGREED_FIELDS:
            if row.get(field) != agreed.get(field):
                errors.append({"turn_id": turn_id, "field": field, "error": "agreed_field_changed"})
        if not isinstance(row.get("rationale"), str) or not row["rationale"].strip():
            errors.append({"turn_id": turn_id, "error": "rationale_missing"})
        confidence = row.get("confidence")
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= float(confidence) <= 1:
            errors.append({"turn_id": turn_id, "error": "confidence_invalid"})
        provenance = row.get("provenance") if isinstance(row.get("provenance"), dict) else {}
        expected = {
            "type": "third_party_supplemental_adjudication", "model": expected_model,
            "task_path": expected_task_path, "blind_pack_sha256": blind_hash,
            "rubric_version": RUBRIC_VERSION,
        }
        if any(provenance.get(key) != value for key, value in expected.items()):
            errors.append({"turn_id": turn_id, "error": "provenance_mismatch"})
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--blind", type=Path, required=True)
    parser.add_argument("--completed", type=Path, required=True)
    parser.add_argument("--expected-model", required=True)
    parser.add_argument("--expected-task-path", required=True)
    args = parser.parse_args()
    errors = validate_supplemental(
        args.blind, args.completed, expected_model=args.expected_model,
        expected_task_path=args.expected_task_path,
    )
    print(json.dumps({"status": "passed" if not errors else "failed", "error_count": len(errors),
                      "errors": errors[:100]}, ensure_ascii=False, indent=2))
    return 0 if not errors else 2


if __name__ == "__main__":
    raise SystemExit(main())
