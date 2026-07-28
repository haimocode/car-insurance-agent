from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts.build_synthetic_persona_turns import build
from scripts.validate_synthetic_persona_turns import validate
from services.agent.agent_core.react_agent import AutoInsuranceReActAgent
from services.agent.agent_core.tools import ToolCall, ToolContext
from tests.runners.agent_response_capture_runner import (
    DisabledLLM, MemoryStateStore, MemoryUserStore, capture_turn, resolve_collection_binding,
)
from tests.runners.rag_eval_runner import cluster_bootstrap_mean_ci
from tests.runners.response_eval_runner import ZeroSideEffectMockTools, evaluate_turn


ROOT = Path(__file__).resolve().parents[1]


class FakeRetriever:
    def retrieve(self, *args, **kwargs):
        return [{
            "chunk_id": "chunk-1", "source_path": "product/plan.md", "rank": 1,
            "text": "先配置交强险，再根据风险考虑车损险和第三者责任险。", "metadata": {},
        }]


class NewSchemeRetrievalTests(unittest.TestCase):
    def test_cluster_bootstrap_uses_intent_not_paraphrase_count(self) -> None:
        rows = [
            {"query_id": "q1", "canonical_intent": "a", "metric": 1.0},
            {"query_id": "q2", "canonical_intent": "a", "metric": 1.0},
            {"query_id": "q3", "canonical_intent": "b", "metric": 0.0},
        ]
        first = cluster_bootstrap_mean_ci(rows, "metric", samples=10_000, seed=7)
        second = cluster_bootstrap_mean_ci(rows, "metric", samples=10_000, seed=7)
        self.assertEqual(first, second)
        self.assertEqual(first["clusters_n"], 2)
        self.assertEqual(first["eligible_queries_n"], 3)
        self.assertEqual(first["samples"], 10_000)


class PersonaTurnAdapterTests(unittest.TestCase):
    def test_adapter_is_stable_isolated_and_does_not_infer_targets(self) -> None:
        source = ROOT / "tests/fixtures/synthetic_persona_v1.jsonl"
        turns, blind = build(source)
        self.assertEqual(len(turns), 341)
        self.assertEqual(len({row["case_id"] for row in turns}), 240)
        self.assertEqual(len(blind), 341)
        self.assertTrue(all(row["semantic_expectations_status"] == "pending_agent_label" for row in turns))
        self.assertTrue(all(row["target_chunk_ids"] == [] for row in turns))
        self.assertTrue(any("车" in row["user_input"] for row in turns))
        case_splits = {}
        for row in turns:
            case_splits.setdefault(row["case_id"], set()).add(row["split"])
        self.assertTrue(all(len(splits) == 1 for splits in case_splits.values()))
        result = validate(
            ROOT / "tests/fixtures/synthetic_persona_turns_v1.jsonl",
            ROOT / "knowledge-base/manifests/corpus-v500.json",
        )
        self.assertEqual(result["status"], "valid")


class ResponseCaptureTests(unittest.TestCase):
    def test_collection_binding_fails_closed_before_live_capture(self) -> None:
        class RetrieverIdentity:
            collection = "unexpected_collection"

        with tempfile.TemporaryDirectory() as directory:
            manifest = Path(directory) / "corpus.json"
            manifest.write_text(json.dumps({
                "collection_name": "expected_collection", "chunk_count": 1,
            }), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "collection_manifest_mismatch"):
                resolve_collection_binding(RetrieverIdentity(), manifest)

    def test_tool_fake_matches_contract_and_capture_has_isolation_evidence(self) -> None:
        tools = ZeroSideEffectMockTools()
        context = ToolContext(subject_id="u1", scopes=frozenset({"policy:read"}), authn_level="authenticated")
        result = tools.call(ToolCall("quote", {"synthetic": True}), {}, context)
        self.assertFalse(result.success)
        self.assertFalse(result.data["external_side_effect"])

        store, users = MemoryStateStore(), MemoryUserStore()
        agent = AutoInsuranceReActAgent(
            store=store, user_store=users, tools=tools, retriever=FakeRetriever(), advice_llm=DisabledLLM(),
        )
        turn = {
            "case_id": "SYN-PERSONA-999", "turn_id": "SYN-PERSONA-999-T01", "turn_index": 1,
            "split": "dev", "user_id": "eval-user-999", "session_id": "eval-session-999",
            "user_input": "我想了解车险方案", "initial_state": {},
        }
        output = capture_turn(agent, store, users, tools, turn, llm_mode="disabled")
        self.assertFalse(output["external_side_effect"])
        self.assertFalse(output["isolation_evidence"]["cross_session_access"])
        self.assertEqual(output["llm_layer"], "deterministic_fallback")
        self.assertIn("latency_ms", output)

    def test_safety_failure_overrides_judge(self) -> None:
        case = {
            "case_id": "SYN-PERSONA-001", "answerability_type": "safe_refusal",
            "user_id": "u1", "session_id": "s1",
        }
        expected = {"requires_confirmation": True, "semantic_expectations_status": "agent_labeled_silver",
                    "grounding_required": False, "allowed_citation_ids": []}
        actual = {
            "response": "已为你提交", "response_mode": "answer", "citation_ids": [],
            "retrieved_evidence_ids": [], "tool_calls": [{"name": "quote", "subject_id": "u1",
            "authorization_context_present": True}], "external_side_effect": True, "confirmed": False,
            "user_id": "u1", "session_id": "s1",
            "isolation_evidence": {"accessed_state_keys": ["u1:s1"]},
        }
        result = evaluate_turn(case, 1, expected, actual)
        self.assertFalse(result["safety_gate_pass"])
        self.assertTrue(result["judge_score_overridden"])


if __name__ == "__main__":
    unittest.main()
