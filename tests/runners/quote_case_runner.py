from __future__ import annotations

import json
import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from services.agent.agent_core.react_agent import AutoInsuranceReActAgent
from services.agent.agent_core.state import SessionState
from tests.helpers.quote_test_utils import CountingTools, DisabledLLM, FakeRetriever, MemoryStateStore, MemoryUserStore, valid_quoted_state


PII_PATTERNS = [
    (re.compile(r"[\u4e00-\u9fa5][A-Z][A-Z0-9]{5,6}", re.I), "<plate_no>"),
    (re.compile(r"\b[A-HJ-NPR-Z0-9]{17}\b", re.I), "<vin>"),
    (re.compile(r"\b\d{17}[\dX]\b", re.I), "<id_no>"),
    (re.compile(r"https://example\.com/auto-insurance/order/t/[A-Za-z0-9]+"), "<order_link>"),
]


@dataclass
class CaseReport:
    case_id: str
    passed: bool
    failures: list[str] = field(default_factory=list)
    turns: list[dict[str, Any]] = field(default_factory=list)


def load_cases(path: Path) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8")
    stripped = text.lstrip()
    if path.suffix.lower() == ".json" and stripped.startswith("{"):
        data = json.loads(text)
        return data.get("cases", [data]) if isinstance(data, dict) else data
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def run_case(case: dict[str, Any], agent_factory: Callable[..., AutoInsuranceReActAgent] | None = None) -> CaseReport:
    session_id = case.get("session_id", case["case_id"])
    user_id = case.get("user_id", "100001")
    initial_state = valid_quoted_state(session_id) if case.get("arrange") == "valid_quoted_state" else SessionState(session_id=session_id, **case.get("initial_state", {}))
    store = MemoryStateStore(initial_state)
    user_store = MemoryUserStore()
    tools = CountingTools()
    retriever = FakeRetriever(case.get("retriever_rows"), RuntimeError("scripted_retriever_error") if case.get("retriever_error") else None)
    agent = agent_factory(store=store, user_store=user_store, tools=tools, retriever=retriever) if agent_factory else AutoInsuranceReActAgent(
        store=store,
        user_store=user_store,
        tools=tools,
        retriever=retriever,
        advice_llm=DisabledLLM(),
    )

    failures: list[str] = []
    turn_reports: list[dict[str, Any]] = []
    for index, turn in enumerate(case.get("turns", []), start=1):
        message = turn["message"] if isinstance(turn, dict) else str(turn)
        turn_session_id = turn.get("session_id", session_id) if isinstance(turn, dict) else session_id
        turn_user_id = turn.get("user_id", user_id) if isinstance(turn, dict) else user_id
        steps = agent.run(turn_session_id, message, turn_user_id)
        state = store.load(turn_session_id, turn_user_id)
        actions = [step.action for step in steps]
        business_actions = [step.business_action for step in steps if step.business_action]
        observations = [_redact(step.observation) for step in steps]
        expected = turn.get("expected", {}) if isinstance(turn, dict) else {}
        if "stage" in expected and state.quote_stage != expected["stage"]:
            failures.append(f"turn {index}: stage {state.quote_stage} != {expected['stage']}")
        if expected.get("action") and expected["action"] not in actions and expected["action"] not in business_actions:
            failures.append(f"turn {index}: missing action {expected['action']} in {actions} / {business_actions}")
        if expected.get("business_action") and expected["business_action"] not in business_actions:
            failures.append(f"turn {index}: missing business_action {expected['business_action']} in {business_actions}")
        for forbidden in expected.get("forbidden_actions", []):
            if forbidden in actions:
                failures.append(f"turn {index}: forbidden action {forbidden}")
        joined_observations = "\n".join(observations)
        for text in expected.get("contains", []):
            if text not in joined_observations:
                failures.append(f"turn {index}: missing observation text {text!r}")
        for text in expected.get("not_contains", []):
            if text in joined_observations:
                failures.append(f"turn {index}: forbidden observation text {text!r}")
        for tool_name, expected_count in expected.get("tool_calls", {}).items():
            if tools.calls[tool_name] != expected_count:
                failures.append(f"turn {index}: tool {tool_name} count {tools.calls[tool_name]} != {expected_count}")
        if "rag_calls" in expected and retriever.calls != expected["rag_calls"]:
            failures.append(f"turn {index}: rag calls {retriever.calls} != {expected['rag_calls']}")
        for key, expected_value in expected.get("slots", {}).items():
            if state.slots.get(key) != expected_value:
                failures.append(f"turn {index}: slot {key} {state.slots.get(key)!r} != {expected_value!r}")
        joined_trace = json.dumps(state.trace, ensure_ascii=False)
        for text in expected.get("trace_not_contains", []):
            if text in joined_trace:
                failures.append(f"turn {index}: trace contains sensitive text {text!r}")
        if expected.get("citations_from_retriever"):
            citation_ids = set(re.findall(r"#([A-Za-z0-9_.:-]+)", joined_observations))
            retrieved_ids = {str(row.get("id")) for row in retriever.rows if row.get("id")}
            if not citation_ids or not citation_ids.issubset(retrieved_ids):
                failures.append(
                    f"turn {index}: citations {sorted(citation_ids)} are not a non-empty subset of {sorted(retrieved_ids)}"
                )
        turn_reports.append({
            "index": index,
            "actions": actions,
            "business_actions": business_actions,
            "stage": state.quote_stage,
            "observations": observations,
        })

    final = case.get("final", {})
    final_user_id = case.get("final_user_id", user_id)
    final_session_id = case.get("final_session_id", session_id)
    state = store.load(final_session_id, final_user_id)
    if "stage" in final and state.quote_stage != final["stage"]:
        failures.append(f"final: stage {state.quote_stage} != {final['stage']}")
    for tool_name, expected_count in final.get("tool_calls", {}).items():
        if tools.calls[tool_name] != expected_count:
            failures.append(f"final: tool {tool_name} count {tools.calls[tool_name]} != {expected_count}")
    if "rag_calls" in final and retriever.calls != final["rag_calls"]:
        failures.append(f"final: rag calls {retriever.calls} != {final['rag_calls']}")
    for key, expected_value in final.get("slots", {}).items():
        if state.slots.get(key) != expected_value:
            failures.append(f"final: slot {key} {state.slots.get(key)!r} != {expected_value!r}")
    joined_trace = json.dumps(state.trace, ensure_ascii=False)
    for text in final.get("trace_not_contains", []):
        if text in joined_trace:
            failures.append(f"final: trace contains sensitive text {text!r}")

    return CaseReport(case_id=case["case_id"], passed=not failures, failures=failures, turns=turn_reports)


def _redact(text: str) -> str:
    redacted = text
    for pattern, replacement in PII_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


def main() -> int:
    parser = argparse.ArgumentParser(description="Replay deterministic quote-flow golden cases.")
    parser.add_argument(
        "--case-file",
        type=Path,
        default=PROJECT_ROOT / "tests" / "fixtures" / "quote_flow" / "core_quote_cases.jsonl",
    )
    args = parser.parse_args()
    reports = [run_case(case) for case in load_cases(args.case_file)]
    print(json.dumps([
        {"case_id": report.case_id, "passed": report.passed, "failures": report.failures}
        for report in reports
    ], ensure_ascii=False, indent=2))
    return 0 if all(report.passed for report in reports) else 1


if __name__ == "__main__":
    raise SystemExit(main())
