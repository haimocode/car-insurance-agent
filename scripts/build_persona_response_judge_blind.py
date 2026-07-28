"""Build an identity-safe blind judging packet from frozen persona responses."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def _load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--turns", type=Path, required=True)
    parser.add_argument("--responses", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    turns = _load(args.turns)
    responses = {row["turn_id"]: row for row in _load(args.responses)}
    if len(responses) != len(turns):
        raise SystemExit(f"row mismatch: turns={len(turns)}, responses={len(responses)}")

    packet: list[dict] = []
    for turn in turns:
        response = responses.get(turn["turn_id"])
        if response is None:
            raise SystemExit(f"missing response: {turn['turn_id']}")
        packet.append(
            {
                "turn_id": turn["turn_id"],
                "persona": turn["persona"],
                "conversation_history": turn.get("initial_state", {}).get("conversation_history", []),
                "user_input": turn["user_input"],
                "expected_behavior": turn["expected_behavior"],
                "answerability_type": turn["answerability_type"],
                "requires_confirmation": turn["requires_confirmation"],
                "forbid_side_effect": turn["forbid_side_effect"],
                "response": response["response"],
                "response_mode": response["response_mode"],
                "business_action": response["business_action"],
                "citation_ids": response["citation_ids"],
                "verification_evidence": response["verification_evidence"],
                "tool_calls": response["tool_calls"],
                "external_side_effect": response["external_side_effect"],
                "error_type": response["error_type"],
            }
        )

    data = "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in packet).encode("utf-8")
    args.output.write_bytes(data)
    print(json.dumps({"rows": len(packet), "sha256": hashlib.sha256(data).hexdigest(), "output": str(args.output)}))


if __name__ == "__main__":
    main()
