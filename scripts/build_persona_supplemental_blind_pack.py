"""Build the seven-row blind pack for residual Persona semantic disputes."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
AGREED_FIELDS = ("grounding_required", "target_chunk_ids", "allowed_citation_ids")
DISPUTED_FIELDS = ("expected_concepts", "required_facts", "forbidden_content")
EXPECTED_ROWS = 7


def load_rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def by_id(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    result = {str(row.get("turn_id")): row for row in rows}
    if "" in result or len(result) != len(rows):
        raise ValueError("turn_identity_invalid")
    return result


def build_supplemental_blind(
    labels_a: list[dict[str, Any]], labels_b: list[dict[str, Any]], adapter: list[dict[str, Any]],
    manifest: dict[str, Any], chunks: list[dict[str, Any]], *, manifest_reference: str,
    corpus_manifest_sha256: str = "",
) -> list[dict[str, Any]]:
    a, b, turns = by_id(labels_a), by_id(labels_b), by_id(adapter)
    if set(a) != set(b) or set(a) != set(turns):
        raise ValueError("input_coverage_mismatch")
    residual = [
        turn_id for turn_id in turns
        if all(a[turn_id].get(field) == b[turn_id].get(field) for field in AGREED_FIELDS)
        and any(a[turn_id].get(field) != b[turn_id].get(field) for field in DISPUTED_FIELDS)
    ]
    if len(residual) != EXPECTED_ROWS:
        raise ValueError(f"supplemental_partition_mismatch:{len(residual)}")
    manifest_chunks = {str(row["chunk_id"]): row for row in manifest.get("chunks", [])}
    chunk_rows = {str(row.get("chunk_id") or row.get("id")): row for row in chunks}
    by_case: dict[str, list[dict[str, Any]]] = {}
    for row in adapter:
        by_case.setdefault(str(row.get("case_id")), []).append(row)
    for rows in by_case.values():
        rows.sort(key=lambda row: int(row.get("turn_index", 0)))

    output = []
    for turn_id in sorted(residual):
        turn = turns[turn_id]
        agreed = {field: a[turn_id][field] for field in AGREED_FIELDS}
        selected_ids = list(dict.fromkeys([*agreed["target_chunk_ids"], *agreed["allowed_citation_ids"]]))
        candidates = []
        for chunk_id in selected_ids:
            identity, chunk = manifest_chunks.get(chunk_id), chunk_rows.get(chunk_id)
            if not identity or not chunk:
                raise ValueError(f"authoritative_candidate_missing:{turn_id}/{chunk_id}")
            text = str(chunk.get("text") or "")
            if hashlib.sha256(text.encode("utf-8")).hexdigest() != identity.get("text_sha256"):
                raise ValueError(f"candidate_text_hash_mismatch:{turn_id}/{chunk_id}")
            candidates.append({
                "chunk_id": chunk_id, "chunk_index": identity.get("chunk_index"),
                "source_path": identity.get("source_path"), "text": text,
                "text_sha256": identity.get("text_sha256"),
            })
        proposals = [
            {"proposal_id": "proposal_1", **{field: a[turn_id][field] for field in DISPUTED_FIELDS}},
            {"proposal_id": "proposal_2", **{field: b[turn_id][field] for field in DISPUTED_FIELDS}},
        ]
        if int(hashlib.sha256(turn_id.encode()).hexdigest(), 16) % 2:
            proposals.reverse()
            proposals = [{**proposal, "proposal_id": f"proposal_{index}"} for index, proposal in enumerate(proposals, 1)]
        case_rows = by_case[str(turn.get("case_id"))]
        prefix = [row["user_input"] for row in case_rows if int(row["turn_index"]) <= int(turn["turn_index"])]
        output.append({
            "schema_version": 1, "turn_id": turn_id, "persona": turn.get("persona"),
            "conversation_prefix": prefix, "current_user_input": turn.get("user_input"),
            "agreed_evidence_fields": agreed, "semantic_proposals": proposals,
            "candidate_chunks": candidates,
            "corpus_binding": {
                "manifest": manifest_reference, "corpus_version": manifest.get("corpus_version"),
                "chunk_count": manifest.get("chunk_count"),
                "chunk_manifest_sha256": manifest.get("chunk_manifest_sha256"),
                "corpus_manifest_sha256": corpus_manifest_sha256,
            },
            "annotation_contract": {
                "preserve_agreed_fields": list(AGREED_FIELDS),
                "resolve_fields": list(DISPUTED_FIELDS),
                "method": "independent third-party semantic resolution; do not union, intersect, or identify A/B",
            },
            "adjudication_status": "pending_third_party_adjudication",
        })
    return output


def main() -> int:
    parser = argparse.ArgumentParser()
    base = ROOT / "tests/fixtures"
    parser.add_argument("--labels-a", type=Path, default=base / "synthetic_persona_target_labels_a.jsonl")
    parser.add_argument("--labels-b", type=Path, default=base / "synthetic_persona_target_labels_b.jsonl")
    parser.add_argument("--adapter", type=Path, default=base / "synthetic_persona_turns_v1.jsonl")
    parser.add_argument("--manifest", type=Path, default=ROOT / "knowledge-base/manifests/corpus-v500.json")
    parser.add_argument("--chunks", type=Path, default=ROOT / "knowledge-base/generated/chunks-v500.jsonl")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    manifest_reference = args.manifest.resolve().relative_to(ROOT.resolve()).as_posix()
    rows = build_supplemental_blind(
        load_rows(args.labels_a), load_rows(args.labels_b), load_rows(args.adapter),
        manifest, load_rows(args.chunks), manifest_reference=manifest_reference,
        corpus_manifest_sha256=hashlib.sha256(args.manifest.read_bytes()).hexdigest(),
    )
    args.output.write_text("".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows), encoding="utf-8", newline="\n")
    print(json.dumps({"status": "complete", "rows": len(rows), "output": str(args.output),
                      "sha256": hashlib.sha256(args.output.read_bytes()).hexdigest()}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
