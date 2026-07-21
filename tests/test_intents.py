from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from services.agent.agent_core.intents import classify_intent
from services.agent.agent_core.react_agent import AutoInsuranceReActAgent
from services.agent.agent_core.state import SessionState, UserProfile


class FakeLLM:
    enabled = True

    def __init__(self, payload: dict | None) -> None:
        self.payload = payload

    def complete_json(self, system_prompt: str, user_prompt: str) -> dict | None:
        self.last_system_prompt = system_prompt
        self.last_user_prompt = user_prompt
        return self.payload


class IntentClassifierTests(unittest.TestCase):
    def test_labeled_fixture_keyword_fallback(self) -> None:
        fixture = Path(__file__).parent / "fixtures" / "intent_labeled.jsonl"
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            for line in fixture.read_text(encoding="utf-8").splitlines():
                case = json.loads(line)
                context = {"pending_action": case.get("pending_action", "")}
                result = classify_intent(case["text"], context=context)
                self.assertEqual(result.name, case["intent"], case)

    def test_advice_and_explicit_quote_are_separate(self) -> None:
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            advice = classify_intent("我的车是油车，我想要购买车险，我应该怎么选择方案？")
            quote = classify_intent("我要正式报价，看看保费多少钱")

        self.assertEqual(advice.name, "plan_advice")
        self.assertEqual(quote.name, "quote")
        self.assertTrue(quote.requires_confirmation)

    def test_schema_failure_and_low_confidence_never_default_to_quote(self) -> None:
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "llm"}):
            invalid = classify_intent("随便聊聊", llm_client=FakeLLM(None))
            low = classify_intent("随便聊聊", llm_client=FakeLLM({"intent": "quote", "confidence": 0.2}))

        self.assertNotEqual(invalid.name, "quote")
        self.assertNotEqual(low.name, "quote")
        self.assertEqual(invalid.name, "needs_clarification")

    def test_pending_control_cannot_be_overridden_by_model(self) -> None:
        payload = {
            "intent": "quote",
            "confidence": 0.99,
            "secondary_intents": [],
            "entities": {},
            "requires_confirmation": True,
            "reason": "incorrect model override",
        }
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "llm"}):
            result = classify_intent(
                "不继续了",
                context={"pending_action": "formal_quote"},
                llm_client=FakeLLM(payload),
            )

        self.assertEqual(result.name, "deny")
        self.assertEqual(result.source, "rule")

    def test_schema_rejects_missing_and_extra_fields(self) -> None:
        base = {
            "intent": "plan_advice",
            "confidence": 0.9,
            "secondary_intents": [],
            "entities": {},
            "requires_confirmation": False,
            "reason": "advice request",
        }
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "llm"}):
            missing = classify_intent("怎么买车险", llm_client=FakeLLM({key: value for key, value in base.items() if key != "reason"}))
            extra = classify_intent("怎么买车险", llm_client=FakeLLM({**base, "tool": "quote"}))

        self.assertNotEqual(missing.source, "model")
        self.assertNotEqual(extra.source, "model")

    def test_model_entities_are_allowlisted_and_pii_payload_is_rejected(self) -> None:
        payload = {
            "intent": "quote",
            "confidence": 0.91,
            "secondary_intents": ["bind_vehicle"],
            "entities": {
                "carrier": "pingan",
                "coverage_plan": "standard_family",
            },
            "requires_confirmation": True,
            "reason": "explicit quote request",
        }
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "llm"}):
            result = classify_intent("我要报价，车牌沪A12345 VIN LSVNV2182E1234567", llm_client=FakeLLM(payload))
            rejected = classify_intent(
                "我要报价，车牌沪A12345",
                llm_client=FakeLLM({**payload, "entities": {**payload["entities"], "plate_no": "沪A12345"}}),
            )

        self.assertEqual(result.entities, {"carrier": "pingan", "coverage_plan": "standard_family"})
        self.assertEqual(result.source, "model")
        self.assertNotEqual(rejected.source, "model")
        self.assertEqual(rejected.entities, {})

    def test_rule_fallback_extracts_energy_type(self) -> None:
        cases = [
            ("我的车是油车，我想买车险怎么选", "fuel"),
            ("我的车是燃油车，我想买车险怎么选", "fuel"),
            ("新能源车险应该怎么买", "new_energy"),
            ("纯电车险怎么选择", "new_energy"),
            ("电车买保险怎么选", "new_energy"),
            ("插混车险怎么选", "hybrid_unspecified"),
            ("增程车险怎么选", "hybrid_unspecified"),
            ("混动车险怎么选", "hybrid_unspecified"),
        ]
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            for text, expected in cases:
                with self.subTest(text=text):
                    result = classify_intent(text)
                    self.assertEqual(result.entities.get("energy_type"), expected)

    def test_energy_type_negation_correction_uses_current_round(self) -> None:
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            result = classify_intent("不是油车，是纯电，我想买车险怎么选")

        self.assertEqual(result.name, "plan_advice")
        self.assertEqual(result.entities.get("energy_type"), "new_energy")

    def test_model_rejects_illegal_energy_type_enum(self) -> None:
        payload = {
            "intent": "plan_advice",
            "confidence": 0.91,
            "secondary_intents": [],
            "entities": {"energy_type": "diesel"},
            "requires_confirmation": False,
            "reason": "advice request",
        }
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "llm"}):
            result = classify_intent("我想买车险怎么选", llm_client=FakeLLM(payload))

        self.assertNotEqual(result.source, "model")
        self.assertNotEqual(result.entities.get("energy_type"), "diesel")


class AgentIntentGateTests(unittest.TestCase):
    def _agent(self, state: SessionState, tools: Mock | None = None, retriever: Mock | None = None) -> AutoInsuranceReActAgent:
        state_store = Mock()
        state_store.backend = "memory"
        state_store.load.return_value = state
        user_store = Mock()
        user_store.backend = "memory"
        user_store.load.return_value = UserProfile(user_id="000001")
        retriever = retriever or Mock()
        retriever.retrieve.return_value = [{
            "id": "plan-template-basic",
            "source_path": "knowledge-base/product-requirements/common/car-insurance-product-requirements.md",
            "rerank_score": 0.91,
            "metadata": {"category": "plan_advice"},
        }]
        return AutoInsuranceReActAgent(
            store=state_store,
            user_store=user_store,
            retriever=retriever,
            advice_llm=FakeLLM(None),
            tools=tools or Mock(),
        )

    def test_plan_advice_retrieves_but_does_not_collect_pii_or_call_tools(self) -> None:
        tools = Mock()
        state = SessionState(session_id="advice-001")
        agent = self._agent(state, tools=tools)

        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            steps = agent.run("advice-001", "我的车是油车，我想要购买车险，我应该怎么选择方案？", "000001")

        self.assertEqual(steps[-1].action, "plan_advice")
        self.assertIn("不需要车牌、VIN 或证件号", steps[-1].observation)
        self.assertEqual(state.pending_action, "formal_quote")
        tools.call.assert_not_called()

    def test_explicit_quote_requires_confirmation_before_collection(self) -> None:
        tools = Mock()
        state = SessionState(session_id="quote-001")
        agent = self._agent(state, tools=tools)

        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            steps = agent.run("quote-001", "我要正式报价，看看保费多少钱", "000001")

        self.assertEqual(steps[-1].action, "ask_confirmation")
        self.assertEqual(state.pending_action, "formal_quote")
        tools.call.assert_not_called()

    def test_current_energy_type_overrides_history(self) -> None:
        state = SessionState(session_id="advice-energy", slots={"energy_type": "fuel"})
        agent = self._agent(state)

        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            agent.run("advice-energy", "不是油车，是纯电，我想买车险怎么选", "000001")

        self.assertEqual(state.slots.get("energy_type"), "new_energy")

    def test_confirmation_requires_context_then_enters_quote_collection(self) -> None:
        no_pending = SessionState(session_id="confirm-001")
        agent = self._agent(no_pending)
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            no_context_steps = agent.run("confirm-001", "确认", "000001")
        self.assertIn("没有待确认", no_context_steps[-1].observation)

        pending = SessionState(session_id="confirm-002", pending_action="formal_quote")
        agent = self._agent(pending)
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            steps = agent.run("confirm-002", "确认", "000001")
        self.assertEqual(pending.last_intent, "quote")
        self.assertEqual(steps[-1].action, "ask_follow_up")


if __name__ == "__main__":
    unittest.main()
