"""Merge agreeing response reviews with third-party adjudications and summarize."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path


FIELDS = (
    "correctness", "completeness", "groundedness", "citation_entailment",
    "hallucination", "correct_refusal", "zero_side_effect", "multiturn_success", "pass",
)


def _load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _stats(rows: list[dict]) -> dict:
    result = {"turns": len(rows), "pass_rate": sum(row["pass"] for row in rows) / len(rows)}
    for field in ("correctness", "completeness", "groundedness", "citation_entailment"):
        values = [row[field] for row in rows if row[field] is not None]
        result[field] = {"eligible": len(values), "mean": sum(values) / len(values) if values else None}
    for field in ("hallucination", "correct_refusal", "zero_side_effect", "multiturn_success"):
        values = [row[field] for row in rows if row[field] is not None]
        result[field] = {
            "eligible": len(values),
            "true": sum(values),
            "rate": sum(values) / len(values) if values else None,
        }
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--turns", type=Path, required=True)
    parser.add_argument("--judge-a", type=Path, required=True)
    parser.add_argument("--judge-b", type=Path, required=True)
    parser.add_argument("--adjudicated", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    args = parser.parse_args()

    turns = {row["turn_id"]: row for row in _load(args.turns)}
    a = {row["turn_id"]: row for row in _load(args.judge_a)}
    b = {row["turn_id"]: row for row in _load(args.judge_b)}
    adjudicated = {row["turn_id"]: row for row in _load(args.adjudicated)}
    if set(turns) != set(a) or set(turns) != set(b):
        raise SystemExit("turn identity mismatch")

    expected_adjudication = set()
    for turn_id in turns:
        score_disagreement = any(
            (a[turn_id][field] is None) != (b[turn_id][field] is None)
            or (
                a[turn_id][field] is not None
                and b[turn_id][field] is not None
                and abs(a[turn_id][field] - b[turn_id][field]) > 1
            )
            for field in ("correctness", "completeness", "groundedness", "citation_entailment")
        )
        flag_disagreement = any(
            a[turn_id][field] != b[turn_id][field]
            for field in ("hallucination", "correct_refusal", "zero_side_effect", "multiturn_success", "pass")
        )
        low_confidence = "low" in (a[turn_id]["confidence"], b[turn_id]["confidence"])
        if score_disagreement or flag_disagreement or low_confidence:
            expected_adjudication.add(turn_id)
    # The blind builder may also select large score differences or low confidence even when
    # the values above agree; accept that conservative superset, but require every direct disagreement.
    if not expected_adjudication.issubset(adjudicated):
        raise SystemExit(f"missing adjudications: {sorted(expected_adjudication - set(adjudicated))[:5]}")

    merged = []
    for turn_id in turns:
        source = adjudicated.get(turn_id, a[turn_id])
        row = {"turn_id": turn_id, **{field: source[field] for field in FIELDS}}
        row["confidence"] = source["confidence"]
        row["reason"] = source["reason"]
        row["provenance"] = "third_party_adjudicated" if turn_id in adjudicated else "independent_double_judge_agreement"
        row["split"] = turns[turn_id]["split"]
        merged.append(row)

    data = "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in merged).encode("utf-8")
    args.output.write_bytes(data)
    by_split = defaultdict(list)
    for row in merged:
        by_split[row["split"]].append(row)
    summary = {
        "schema_version": 1,
        "status": "complete",
        "provenance": "agent_judged_silver",
        "turns": len(merged),
        "adjudicated_turns": len(adjudicated),
        "output_sha256": hashlib.sha256(data).hexdigest(),
        "overall": _stats(merged),
        "by_split": {key: _stats(value) for key, value in sorted(by_split.items())},
    }
    args.summary.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
