import json
import os
import unittest
from unittest.mock import patch

from services.agent.agent_core.contracts import CitationAnchor, GateOutcome
from services.agent.agent_core.execution_trace import ExecutionTraceRecorder, sanitize_execution_trace
from services.agent.agent_core.react_agent import AutoInsuranceReActAgent
from services.rag.hybrid import verify_citation_ids_v2
from tests.helpers.quote_test_utils import (
    CountingTools,
    DisabledLLM,
    FakeRetriever,
    MemoryStateStore,
    MemoryUserStore,
)


class TraceEntailment:
    def __init__(self):
        self.invocation_history = []
        self.last_invocation = {
            "attempted": False, "success": False, "schema_valid": False,
            "provider": "deepseek", "model": "judge-model", "latency_ms": 0,
        }

    def verify(self, claims, evidence):
        invocation = {
            "attempted": True, "success": True, "schema_valid": True,
            "provider": "deepseek", "model": "judge-model", "latency_ms": 2,
            "fallback_reason": "", "schema_failure_code": "",
        }
        self.last_invocation = invocation
        self.invocation_history.append(invocation)
        return True


class V2TraceTests(unittest.TestCase):
    def test_trace_contains_ids_and_hashes_but_no_raw_query_or_chunk_text(self):
        recorder = ExecutionTraceRecorder()
        recorder.record("subspan", node="retrieve_knowledge", component="hybrid", status="success", fingerprint="query-secret")
        recorder.record("verification", node="verify_retrieval", status="passed", reason_code="evidence_verified", verification=GateOutcome("passed", "evidence_verified", {"accepted": 1}), citation_refs=[])
        payload = sanitize_execution_trace(recorder.events)
        encoded = json.dumps(payload, ensure_ascii=False)
        self.assertNotIn("query-secret", encoded)
        self.assertNotIn("raw query", encoded.lower())

    def test_citation_closure_rejects_unknown_and_duplicate_ids(self):
        anchor = CitationAnchor("evidence-1", "kb/quote.md", "chunk-a", 1, "kb/quote.md#chunk-a", corpus_version="c1", manifest_version="m1", score=.8, score_rounded=.8)
        self.assertEqual(verify_citation_ids_v2(["chunk-a"], [anchor]).status, "passed")
        self.assertEqual(verify_citation_ids_v2(["missing"], [anchor]).reason_code, "citation_unknown")
        self.assertEqual(verify_citation_ids_v2(["chunk-a", "chunk-a"], [anchor]).reason_code, "citation_duplicate")

    def test_anchor_contract_records_rounded_score(self):
        anchor = CitationAnchor("evidence-1", "kb/quote.md", "chunk-a", 1, score=.123456789, score_rounded=.123457)
        self.assertEqual(anchor.score_rounded, round(anchor.score, 6))

    def test_graph_records_independent_entailment_invocation_without_content(self):
        judge = TraceEntailment()
        agent = AutoInsuranceReActAgent(
            store=MemoryStateStore(), user_store=MemoryUserStore(), tools=CountingTools(),
            retriever=FakeRetriever(), advice_llm=DisabledLLM(), claim_entailment=judge,
        )
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            result = agent.run_detailed(
                "entailment-trace", "燃油车购买车险时应该怎么选择方案？", "trace-user",
            )

        events = [
            item for item in result.execution_trace
            if item.get("event") == "llm_invocation" and item.get("node") == "entailment_llm"
        ]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["status"], "success")
        self.assertEqual(events[0]["model"], "judge-model")
        encoded = json.dumps(events, ensure_ascii=False)
        self.assertNotIn("燃油车购买", encoded)
        self.assertNotIn("交强险合规", encoded)


if __name__ == "__main__":
    unittest.main()
