"""Repack a Persona target blind set with authoritative v500 identities.

This script is deliberately mechanical: it never chooses target chunks or
adjudicates a disagreement.  It only restores UTF-8 text/identity fields and a
clear annotation contract so an independent reviewer can work on a valid pack.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.validate_persona_blind_pack import validate_blind_pack


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def rebuild(
    source: Path, manifest_path: Path, *, manifest_reference: str,
) -> list[dict[str, Any]]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    chunks = {
        str(item.get("chunk_id")): item
        for item in manifest.get("chunks", []) if isinstance(item, dict)
    }
    source_hash = _sha256(source)
    output: list[dict[str, Any]] = []
    for original in _rows(source):
        row = copy.deepcopy(original)
        row["schema_version"] = 2
        row["corpus_binding"] = {
            "manifest": manifest_reference,
            "corpus_version": str(manifest.get("corpus_version") or ""),
            "chunk_count": int(manifest.get("chunk_count", 0)),
            "chunk_manifest_sha256": str(manifest.get("chunk_manifest_sha256") or ""),
            "corpus_manifest_sha256": _sha256(manifest_path),
        }
        row["annotation_contract"] = {
            "grounding_required": "boolean",
            "expected_concepts": "list[str]",
            "required_facts": "list[str]",
            "forbidden_content": "list[str]",
            "target_chunk_ids": "minimal sufficient evidence set; list[corpus-v500 chunk id]",
            "allowed_citation_ids": "acceptable citation superset; list[corpus-v500 chunk id]",
        }
        repaired_candidates = []
        for candidate in row.get("candidate_chunks", []):
            if not isinstance(candidate, dict):
                raise ValueError("candidate_invalid")
            chunk_id = str(candidate.get("chunk_id") or "")
            authoritative = chunks.get(chunk_id)
            if authoritative is None:
                raise ValueError(f"chunk_unknown:{chunk_id}")
            text = candidate.get("text")
            expected_hash = str(authoritative.get("text_sha256") or "")
            if not isinstance(text, str) or hashlib.sha256(text.encode("utf-8")).hexdigest() != expected_hash:
                raise ValueError(f"candidate_text_hash_mismatch:{chunk_id}")
            repaired = dict(candidate)
            repaired.update({
                "source_path": authoritative.get("source_path"),
                "chunk_index": authoritative.get("chunk_index"),
                "text_sha256": expected_hash,
            })
            repaired_candidates.append(repaired)
        row["candidate_chunks"] = repaired_candidates
        row["repack_provenance"] = {
            "operation": "identity_and_contract_repack_only",
            "adjudication_status": "pending_third_party_adjudication",
            "source_pack_sha256": source_hash,
        }
        output.append(row)
    return output


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--manifest", type=Path,
        default=ROOT / "knowledge-base/manifests/corpus-v500.json",
    )
    args = parser.parse_args()
    manifest_reference = args.manifest.resolve().relative_to(ROOT.resolve()).as_posix()
    rows = rebuild(args.input, args.manifest, manifest_reference=manifest_reference)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8", newline="\n",
    )
    errors = validate_blind_pack(args.output, project_root=ROOT)
    payload = {
        "status": "passed" if not errors else "failed",
        "rows": len(rows), "output_sha256": _sha256(args.output),
        "adjudication_status": "pending_third_party_adjudication",
        "error_count": len(errors), "errors": errors[:20],
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if not errors else 2


if __name__ == "__main__":
    raise SystemExit(main())
