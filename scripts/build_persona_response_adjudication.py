"""Build an anonymous adjudication packet for response-judge disagreements."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


SCORES = ("correctness", "completeness", "groundedness", "citation_entailment")
FLAGS = ("pass", "hallucination", "correct_refusal", "zero_side_effect", "multiturn_success")


def _load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--blind", type=Path, required=True)
    parser.add_argument("--judge-a", type=Path, required=True)
    parser.add_argument("--judge-b", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    blind = {row["turn_id"]: row for row in _load(args.blind)}
    a = {row["turn_id"]: row for row in _load(args.judge_a)}
    b = {row["turn_id"]: row for row in _load(args.judge_b)}
    if set(blind) != set(a) or set(blind) != set(b):
        raise SystemExit("turn identity mismatch")

    packet = []
    for turn_id in blind:
        reasons = []
        for field in SCORES:
            av, bv = a[turn_id][field], b[turn_id][field]
            if (av is None) != (bv is None) or (av is not None and bv is not None and abs(av - bv) > 1):
                reasons.append(field)
        for field in FLAGS:
            if a[turn_id][field] != b[turn_id][field]:
                reasons.append(field)
        if "low" in (a[turn_id]["confidence"], b[turn_id]["confidence"]):
            reasons.append("low_confidence")
        if not reasons:
            continue

        candidates = []
        for row in (a[turn_id], b[turn_id]):
            candidates.append({field: row[field] for field in (*SCORES, *FLAGS, "confidence", "reason")})
        if int(hashlib.sha256(turn_id.encode()).hexdigest(), 16) % 2:
            candidates.reverse()
        packet.append(
            {
                "turn_id": turn_id,
                "case": blind[turn_id],
                "disagreement_fields": sorted(set(reasons)),
                "candidate_reviews": candidates,
            }
        )

    data = "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in packet).encode("utf-8")
    args.output.write_bytes(data)
    print(json.dumps({"rows": len(packet), "sha256": hashlib.sha256(data).hexdigest(), "output": str(args.output)}))


if __name__ == "__main__":
    main()
