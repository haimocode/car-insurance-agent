from __future__ import annotations

import unittest
from unittest.mock import Mock

from services.agent.agent_core.react_agent import AutoInsuranceReActAgent
from services.agent.agent_core.state import SessionState, UserProfile
from services.rag.retriever import DEFAULT_COLLECTION, TwoStageRetriever, judge_rule_constraints


class RetrievalConstraintTests(unittest.TestCase):
    def test_default_collection_is_immutable_v500(self) -> None:
        self.assertEqual("insurance_knowledge_chunks_v500_673b2b5b521b", DEFAULT_COLLECTION)

    def test_knowledge_type_allowlist_builds_safe_milvus_filter(self) -> None:
        retriever = TwoStageRetriever()
        expression = retriever._filter(
            "quote", None, None, ("regulation", "claims_liability"),
        )
        self.assertEqual(
            'business_type == "quote" and knowledge_type in ["regulation", "claims_liability"]',
            expression,
        )
        self.assertEqual('business_type == "quote"', retriever._filter("quote", None, None, ()))
        with self.assertRaisesRegex(ValueError, "knowledge_type_not_allowed"):
            retriever._filter("quote", None, None, ('regulation"] or id > 0',))
        with self.assertRaisesRegex(ValueError, "knowledge_types_must_be_sequence"):
            retriever._filter("quote", None, None, "regulation")

    def test_compulsory_insurance_raise_requires_clarification(self) -> None:
        decision = judge_rule_constraints("交强险调高", [])

        self.assertTrue(decision.blocks_tool_call)
        self.assertEqual(decision.reason, "compulsory_insurance_limit_not_user_adjustable")
        self.assertIn("三者险", decision.user_message)

    def test_third_party_raise_is_not_blocked(self) -> None:
        decision = judge_rule_constraints("三者险调高到500万", [])

        self.assertFalse(decision.blocks_tool_call)

    def test_compulsory_insurance_only_is_not_raise_badcase(self) -> None:
        decision = judge_rule_constraints("只买交强险", [])

        self.assertFalse(decision.blocks_tool_call)

    def test_agent_does_not_quote_compulsory_insurance_raise(self) -> None:
        state_store = Mock()
        state_store.backend = "memory"
        state_store.load.return_value = SessionState(
            session_id="badcase-001",
            slots={
                "vehicle_bound": "true",
                "plate_no": "TEST-PLATE",
                "vin": "TESTVIN0000000001",
                "owner_name": "Test User",
                "id_no": "TEST-ID",
                "coverage_plan": "standard_family",
            },
        )
        user_store = Mock()
        user_store.backend = "memory"
        user_store.load.return_value = UserProfile(user_id="000001")
        retriever = Mock()
        retriever.retrieve.return_value = [{
            "id": "rule-compulsory-limit",
            "source_path": "quote-rules/common/quote-request-initial-rules.md",
            "rerank_score": 0.98,
            "metadata": {"section": "交强险保额调整硬约束"},
        }]
        tools = Mock()
        agent = AutoInsuranceReActAgent(
            store=state_store,
            user_store=user_store,
            retriever=retriever,
            tools=tools,
        )

        steps = agent.run("badcase-001", "交强险调高", "000001")

        self.assertEqual(steps[-1].action, "ask_follow_up")
        self.assertIn("三者险", steps[-1].observation)
        self.assertFalse(any(step.action == "tool_call:quote" for step in steps))
        tools.call.assert_not_called()


if __name__ == "__main__":
    unittest.main()
