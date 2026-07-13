from __future__ import annotations

import json
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from services.agent.agent_core.intents import classify_intent


def main() -> int:
    fixture = Path(__file__).parent / "fixtures" / "intent_labeled.jsonl"
    total = 0
    hits = 0
    os.environ.setdefault("INTENT_CLASSIFIER_MODE", "keyword_only")
    for line in fixture.read_text(encoding="utf-8").splitlines():
        case = json.loads(line)
        result = classify_intent(case["text"], context={"pending_action": case.get("pending_action", "")})
        total += 1
        hits += int(result.name == case["intent"])
        print(json.dumps({
            "text": case["text"],
            "expected": case["intent"],
            "actual": result.name,
            "confidence": result.confidence,
            "source": result.source,
        }, ensure_ascii=False))
    accuracy = hits / total if total else 0.0
    print(json.dumps({"total": total, "hits": hits, "accuracy": accuracy}, ensure_ascii=False))
    return 0 if accuracy >= 0.90 else 1


if __name__ == "__main__":
    raise SystemExit(main())
