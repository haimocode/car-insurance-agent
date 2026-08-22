from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest.mock import patch

from services.agent.agent_core.react_agent import AutoInsuranceReActAgent
from tests.helpers.quote_test_utils import CountingTools, DisabledLLM, FakeRetriever, MemoryStateStore, MemoryUserStore, TestClaimEntailment
from tests.runners.quote_case_runner import load_cases, run_case


class QuoteMultiturnTests(unittest.TestCase):
    def _agent_parts(self) -> tuple[AutoInsuranceReActAgent, MemoryStateStore, CountingTools, FakeRetriever, MemoryUserStore]:
        store = MemoryStateStore()
        tools = CountingTools()
        retriever = FakeRetriever()
        user_store = MemoryUserStore()
        agent = AutoInsuranceReActAgent(
            store=store,
            user_store=user_store,
            tools=tools,
            retriever=retriever,
            advice_llm=DisabledLLM(),
            claim_entailment=TestClaimEntailment(),
        )
        return agent, store, tools, retriever, user_store

    def test_happy_path_binds_once_quotes_once_and_repeat_confirm_is_idempotent(self) -> None:
        agent, store, tools, retriever, user_store = self._agent_parts()
        turns = [
            "我要正式报价",
            "确认",
            "车牌沪A12345 VIN LSVNV2182E1234567",
            "姓名张三 身份证110101199001011234 广州 按刚才推荐的",
            "确认",
            "确认",
            "确认",
        ]

        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            all_actions = []
            for turn in turns:
                all_actions.extend(step.action for step in agent.run("happy", turn, "100001"))

        state = store.load("happy")
        profile = user_store.load("100001")
        self.assertEqual(state.quote_stage, "quoted")
        self.assertEqual(tools.calls["bind_vehicle"], 1)
        self.assertEqual(tools.calls["quote"], 1)
        self.assertEqual(retriever.calls, 0)
        self.assertIn("tool_call:quote", all_actions)
        self.assertNotIn("quote_stage", profile.slots)
        self.assertNotIn("quote_status", profile.slots)

    def test_advice_confirmation_enters_quote_and_only_advice_uses_rag(self) -> None:
        agent, store, tools, retriever, _ = self._agent_parts()
        turns = [
            "我的车是混动，我想买车险，应该怎么选择方案？",
            "确认",
            "车牌粤A12345 VIN LSVNV2182E1234567",
            "姓名李四 身份证110101199001011234 广州市 标准家庭方案",
            "确认",
            "确认",
        ]

        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            for turn in turns:
                agent.run("advice", turn, "100001")

        self.assertEqual(store.load("advice").quote_stage, "quoted")
        self.assertEqual(tools.calls["bind_vehicle"], 1)
        self.assertEqual(tools.calls["quote"], 1)
        self.assertEqual(retriever.calls, 1)

    def test_slot_only_needs_clarification_does_not_interrupt_active_quote(self) -> None:
        agent, store, tools, _, _ = self._agent_parts()

        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            agent.run("slot-only", "我要正式报价", "100001")
            agent.run("slot-only", "确认", "100001")
            steps = agent.run("slot-only", "车牌沪A12345 VIN LSVNV2182E1234567", "100001")

        self.assertEqual(store.load("slot-only").quote_stage, "collecting_quote_data")
        self.assertIn("tool_call:bind_vehicle", [step.action for step in steps])
        self.assertEqual(tools.calls["bind_vehicle"], 1)

    def test_golden_quote_case_runner(self) -> None:
        cases = load_cases(Path(__file__).parent / "fixtures" / "quote_flow" / "core_quote_cases.jsonl")

        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            reports = [run_case(case) for case in cases]

        failures = {report.case_id: report.failures for report in reports if not report.passed}
        self.assertEqual(failures, {})


if __name__ == "__main__":
    unittest.main()
