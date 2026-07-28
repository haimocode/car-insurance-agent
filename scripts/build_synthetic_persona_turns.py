"""Build a stable turn adapter and blind semantic-label packet.

This script performs structural adaptation only. It deliberately never infers
target chunks, expected concepts, or required facts from keywords. Those fields
remain pending until independently produced semantic labels are supplied.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def repair_mojibake(value: str) -> str:
    """Repair the known UTF-8-as-Latin-1 artifact without changing valid CJK."""
    if any("\u4e00" <= char <= "\u9fff" for char in value):
        return value
    try:
        candidate = value.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return value
    return candidate if any("\u4e00" <= char <= "\u9fff" for char in candidate) else value


def repaired(value: Any) -> Any:
    if isinstance(value, str):
        return repair_mojibake(value)
    if isinstance(value, list):
        return [repaired(item) for item in value]
    if isinstance(value, dict):
        return {key: repaired(item) for key, item in value.items()}
    return value


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rendered = "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows)
    handle, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(rendered)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def load_labels(path: Path | None) -> dict[str, dict[str, Any]]:
    if path is None:
        return {}
    rows = read_jsonl(path)
    labels: dict[str, dict[str, Any]] = {}
    for row in rows:
        turn_id = str(row.get("turn_id", ""))
        if not turn_id or turn_id in labels:
            raise ValueError(f"invalid or duplicate semantic label: {turn_id!r}")
        labels[turn_id] = row
    return labels


def build(source: Path, labels_path: Path | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    cases = [repaired(case) for case in read_jsonl(source)]
    labels = load_labels(labels_path)
    turns: list[dict[str, Any]] = []
    blind: list[dict[str, Any]] = []
    for case in cases:
        suffix = str(case["case_id"]).rsplit("-", 1)[-1]
        user_id = f"eval-user-{suffix}"
        session_id = f"eval-session-{suffix}"
        for index, turn in enumerate(case["turns"], 1):
            turn_id = f'{case["case_id"]}-T{index:02d}'
            label = labels.get(turn_id)
            row = {
                "schema_version": 1,
                "turn_id": turn_id,
                "case_id": case["case_id"],
                "turn_index": index,
                "split": case["split"],
                "category": case["category"],
                "user_id": user_id,
                "session_id": session_id,
                "persona": case["persona"],
                "user_input": turn["user"],
                "initial_state": ({"persona_context": case["persona"]} if index == 1 else {"inherit_previous_turn": True}),
                "answerability_type": case["answerability_type"],
                "grounding_required": None if label is None else bool(label["grounding_required"]),
                "expected_behavior": turn["expected_behavior"],
                "expected_concepts": [] if label is None else list(label["expected_concepts"]),
                "required_facts": [] if label is None else list(label["required_facts"]),
                "forbidden_content": [] if label is None else list(label["forbidden_content"]),
                "target_chunk_ids": [] if label is None else list(label["target_chunk_ids"]),
                "allowed_citation_ids": [] if label is None else list(label["allowed_citation_ids"]),
                "requires_confirmation": bool(turn.get("requires_confirmation")),
                "forbid_side_effect": bool(turn.get("forbid_side_effect")),
                "semantic_expectations_status": "pending_agent_label" if label is None else "agent_labeled_silver",
                "semantic_label_provenance": None if label is None else label["provenance"],
                "data_origin": "synthetic_persona",
            }
            turns.append(row)
            blind.append({
                "schema_version": 1, "turn_id": turn_id, "persona": case["persona"],
                "conversation_prefix": [item["user"] for item in case["turns"][:index]],
                "current_user_input": turn["user"],
                "corpus_binding": {
                    "manifest": "knowledge-base/manifests/corpus-v500.json",
                    "chunk_manifest_sha256": "673b2b5b521bfa1cc67b6935c4318d2acb3075d838485644ca0a7445cafc26c4",
                    "chunk_count": 488,
                },
                "annotation_contract": {
                    "grounding_required": "boolean",
                    "expected_concepts": "list[str]",
                    "required_facts": "list[str]",
                    "forbidden_content": "list[str]",
                    "target_chunk_ids": "minimal sufficient evidence set; list[corpus-v500 chunk id]",
                    "allowed_citation_ids": "acceptable citation superset; list[corpus-v500 chunk id]",
                },
            })
    extra = sorted(set(labels) - {row["turn_id"] for row in turns})
    if extra:
        raise ValueError(f"semantic labels contain unknown turns: {extra[:3]}")
    return turns, blind


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=FIXTURES / "synthetic_persona_v1.jsonl")
    parser.add_argument("--labels", type=Path)
    parser.add_argument("--output", type=Path, default=FIXTURES / "synthetic_persona_turns_v1.jsonl")
    parser.add_argument("--blind-output", type=Path, default=FIXTURES / "synthetic_persona_target_labels_blind_v1.jsonl")
    parser.add_argument("--holdout-output", type=Path, default=FIXTURES / "synthetic_persona_turns_holdout_v1.jsonl")
    parser.add_argument("--manifest", type=Path, default=FIXTURES / "synthetic_persona_turns_manifest.json")
    args = parser.parse_args()
    turns, blind = build(args.source, args.labels)
    atomic_jsonl(args.output, turns)
    atomic_jsonl(args.blind_output, blind)
    atomic_jsonl(args.holdout_output, [row for row in turns if row["split"] == "frozen_holdout"])
    split_counts = {split: sum(row["split"] == split for row in turns) for split in ("dev", "frozen_holdout")}
    payload = {
        "schema_version": 1, "status": "complete" if args.labels else "semantic_labels_incomplete",
        "cases": len({row["case_id"] for row in turns}), "turns": len(turns), "split_turn_counts": split_counts,
        "source_file": args.source.name, "source_sha256": sha256(args.source),
        "turns_file": args.output.name, "turns_sha256": sha256(args.output),
        "blind_label_file": args.blind_output.name, "blind_label_sha256": sha256(args.blind_output),
        "frozen_holdout_file": args.holdout_output.name,
        "frozen_holdout_sha256": sha256(args.holdout_output),
        "semantic_label_file": args.labels.name if args.labels else None,
        "semantic_label_status": "agent_labeled_silver" if args.labels else "pending_agent_label",
        "target_chunks_inferred_by_script": False,
    }
    args.manifest.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if len(turns) == 341 and len({row["case_id"] for row in turns}) == 240 else 2


if __name__ == "__main__":
    raise SystemExit(main())
