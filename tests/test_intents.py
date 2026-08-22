from __future__ import annotations

import json
import math
import os
import unittest
from copy import deepcopy
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

from services.agent.agent_core.intents import classify_intent
from services.agent.agent_core.react_agent import AutoInsuranceReActAgent
from services.agent.agent_core.state import SessionState, UserProfile
from tests.helpers.quote_test_utils import CountingTools, DisabledLLM, FakeRetriever, MemoryStateStore, MemoryUserStore, TestClaimEntailment


class FakeLLM:
    enabled = True

    def __init__(self, payload: dict | None) -> None:
        self.payload = payload

    def complete_json(self, system_prompt: str, user_prompt: str) -> dict | None:
        self.last_system_prompt = system_prompt
        self.last_user_prompt = user_prompt
        return self.payload


class EvidenceLLM:
    enabled = True

    def __init__(self, payloads: list[Any], *, failure_reason: str = "") -> None:
        self.payloads = list(payloads)
        self.failure_reason = failure_reason
        self.last_invocation: dict[str, Any] = {}

    def complete_json(self, system_prompt: str, user_prompt: str) -> Any:
        self.last_system_prompt = system_prompt
        self.last_user_prompt = user_prompt
        payload = self.payloads.pop(0)
        parsed = payload is not None
        self.last_invocation = {
            "attempted": True, "success": parsed, "parsed": parsed, "schema_valid": False,
            "provider": "test", "model": "intent-fixture", "latency_ms": 1.0,
            "fallback_reason": "" if parsed else self.failure_reason,
            "schema_failure_code": "",
        }
        return payload


class IntentClassifierTests(unittest.TestCase):
    @staticmethod
    def _model_payload(intent: str) -> dict:
        return {
            "intent": intent,
            "confidence": 0.96,
            "secondary_intents": [],
            "entities": {},
            "requires_confirmation": False,
            "reason": "adversarial test classification",
        }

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

    def test_non_transactional_insurance_question_uses_knowledge_qa(self) -> None:
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            result = classify_intent("车辆维修时保险公司一般关注哪些材料")

        self.assertEqual(result.name, "knowledge_qa")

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

    def test_intent_schema_failure_codes_are_specific_low_cardinality_and_payload_free(self) -> None:
        base = self._model_payload("knowledge_qa")
        fixtures = [
            (["raw-secret"], "intent_payload_type"),
            ({**base, "unexpected_secret_key": True}, "intent_keys"),
            ({**base, "intent": 7}, "intent_name_type"),
            ({**base, "intent": "raw-secret-intent"}, "intent_name_value"),
            ({**base, "confidence": "raw-secret"}, "intent_confidence_type"),
            ({**base, "confidence": 1.5}, "intent_confidence_range"),
            ({**base, "secondary_intents": "raw-secret"}, "intent_secondary_type"),
            ({**base, "secondary_intents": [7]}, "intent_secondary_item_type"),
            ({**base, "secondary_intents": ["raw-secret"]}, "intent_secondary_item_value"),
            ({**base, "entities": "raw-secret"}, "intent_entities_type"),
            ({**base, "entities": {"plate_no": "raw-secret"}}, "intent_entity_key"),
            ({**base, "entities": {"carrier": {"raw-secret": True}}}, "intent_entity_value_type"),
            ({**base, "entities": {"carrier": math.nan}}, "intent_entity_value_type"),
            ({**base, "entities": {"energy_type": "raw-secret"}}, "intent_energy_type_value"),
            ({**base, "requires_confirmation": "raw-secret"}, "intent_confirmation_type"),
            ({**base, "reason": {"raw-secret": True}}, "intent_reason_type"),
            ({**base, "reason": "raw-secret" * 30}, "intent_reason_length"),
        ]
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "llm"}):
            for payload, expected in fixtures:
                with self.subTest(expected=expected):
                    client = EvidenceLLM([payload])
                    classify_intent("请解释车险规则", llm_client=client)
                    self.assertEqual("intent_schema_invalid", client.last_invocation["fallback_reason"])
                    self.assertEqual(expected, client.last_invocation["schema_failure_code"])
                    self.assertFalse(client.last_invocation["schema_valid"])
                    self.assertNotIn("raw-secret", json.dumps(client.last_invocation))

    def test_intent_schema_success_and_json_failure_clear_prior_code(self) -> None:
        client = EvidenceLLM([
            {**self._model_payload("knowledge_qa"), "extra": "secret"},
            self._model_payload("knowledge_qa"),
            None,
        ], failure_reason="invalid_assistant_json")
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "llm"}):
            classify_intent("请解释车险规则", llm_client=client)
            self.assertEqual("intent_keys", client.last_invocation["schema_failure_code"])
            classify_intent("请解释车险规则", llm_client=client)
            self.assertEqual("", client.last_invocation["schema_failure_code"])
            self.assertEqual("", client.last_invocation["fallback_reason"])
            classify_intent("请解释车险规则", llm_client=client)
            self.assertEqual("", client.last_invocation["schema_failure_code"])
            self.assertEqual("invalid_assistant_json", client.last_invocation["fallback_reason"])

    def test_low_confidence_and_policy_override_are_not_schema_failures(self) -> None:
        low_payload = {**self._model_payload("quote"), "confidence": 0.2}
        low_client = EvidenceLLM([low_payload])
        override_client = EvidenceLLM([self._model_payload("query_policy")])
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "llm"}):
            low = classify_intent("请解释车险规则", llm_client=low_client)
            overridden = classify_intent(
                "我问的是在老家买的保单，车现在长期在杭州开。", llm_client=override_client,
            )

        self.assertNotEqual("quote", low.name)
        self.assertTrue(low_client.last_invocation["schema_valid"])
        self.assertEqual("", low_client.last_invocation["fallback_reason"])
        self.assertEqual("", low_client.last_invocation["schema_failure_code"])
        self.assertEqual("knowledge_qa", overridden.name)
        self.assertEqual("policy_specificity_guard", overridden.source)
        self.assertTrue(override_client.last_invocation["schema_valid"])
        self.assertEqual("", override_client.last_invocation["fallback_reason"])
        self.assertEqual("", override_client.last_invocation["schema_failure_code"])

    def test_intent_prompt_declares_exact_schema_types_and_values(self) -> None:
        client = EvidenceLLM([self._model_payload("knowledge_qa")])
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "llm"}):
            classify_intent("请解释车险规则", llm_client=client)
        prompt = client.last_system_prompt
        for required in (
            "exactly these six keys", "no others", "must not be a boolean",
            "secondary_intents must be an array", "requires_confirmation must be a JSON boolean",
            "reason must be a string of at most 160 characters",
        ):
            self.assertIn(required, prompt)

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

    def test_policy_guard_rejects_record_lookup_for_general_policy_rules(self) -> None:
        cases = [
            "我问的是在老家买的保单，车现在长期在杭州开。",
            "外地买的保单在杭州能不能使用？",
            "异地投保后理赔流程是什么？",
            "不用查我的保单，只问异地使用规则。",
            "不是查我的保单，我只想了解变更规则。",
            "帮我查一下我的保单在杭州能不能用。",
            "怎么查保单？",
            "查保单需要什么材料？",
            "我的保单。",
            "查。",
        ]
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "llm"}):
            for text in cases:
                with self.subTest(text=text):
                    result = classify_intent(text, llm_client=FakeLLM(self._model_payload("query_policy")))
                    self.assertEqual("knowledge_qa", result.name)
                    self.assertEqual("policy_specificity_guard", result.source)

    def test_policy_guard_preserves_explicit_specific_record_queries(self) -> None:
        cases = [
            "帮我查我的保单",
            "帮我查我的保单状态",
            "这张保单当前状态怎么样？",
            "是否已经出单？",
            "帮我查询当前承保状态",
            "我的保单号是多少？",
            "check my policy status",
        ]
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "llm"}):
            for text in cases:
                with self.subTest(text=text):
                    result = classify_intent(text, llm_client=FakeLLM(self._model_payload("knowledge_qa")))
                    self.assertEqual("query_policy", result.name)
                    self.assertEqual("policy_specificity_guard", result.source)

    def test_keyword_policy_specificity_uses_the_same_boundary(self) -> None:
        cases = {
            "我问的是在老家买的保单，车现在长期在杭州开。": "knowledge_qa",
            "异地投保后理赔流程是什么？": "knowledge_qa",
            "怎么查保单？": "knowledge_qa",
            "查保单需要什么材料？": "knowledge_qa",
            "保单是什么意思？": "knowledge_qa",
            "我的保单。": "knowledge_qa",
            "帮我查我的保单": "query_policy",
            "这张保单当前状态怎么样？": "query_policy",
            "我的保单号是多少？": "query_policy",
        }
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            for text, expected in cases.items():
                with self.subTest(text=text):
                    self.assertEqual(expected, classify_intent(text).name)


class AgentIntentGateTests(unittest.TestCase):
    def _agent(self, state: SessionState, tools: Mock | None = None, retriever: Any | None = None) -> AutoInsuranceReActAgent:
        state_store = Mock()
        state_store.backend = "memory"
        state_store.load.return_value = state
        user_store = Mock()
        user_store.backend = "memory"
        user_store.load.return_value = UserProfile(user_id="000001")
        retriever = retriever or FakeRetriever([{
            "id": "plan-template-basic",
            "text": "insurance coverage plan guidance for selecting vehicle coverage and plan options",
            "source_path": "knowledge-base/product-requirements/common/car-insurance-product-requirements.md",
            "rerank_score": 0.91,
            "metadata": {"category": "plan_advice", "status": "effective"},
        }])
        return AutoInsuranceReActAgent(
            store=state_store,
            user_store=user_store,
            retriever=retriever,
            advice_llm=FakeLLM(None),
            claim_entailment=TestClaimEntailment(),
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
        saved = agent.store.save.call_args.args[0]
        self.assertEqual(saved.pending_action, "formal_quote")
        tools.call.assert_not_called()

    def test_explicit_quote_requires_confirmation_before_collection(self) -> None:
        tools = Mock()
        state = SessionState(session_id="quote-001")
        agent = self._agent(state, tools=tools)

        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            steps = agent.run("quote-001", "我要正式报价，看看保费多少钱", "000001")

        self.assertEqual(steps[-1].action, "ask_confirmation")
        saved = agent.store.save.call_args.args[0]
        self.assertEqual(saved.pending_action, "formal_quote")
        tools.call.assert_not_called()
        self.assertEqual("", agent._business_action_for("ask_confirmation"))
        self.assertEqual("", agent._business_action_for("ask_follow_up"))

    def test_current_energy_type_overrides_history(self) -> None:
        state = SessionState(session_id="advice-energy", slots={"energy_type": "fuel"})
        agent = self._agent(state)

        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            agent.run("advice-energy", "不是油车，是纯电，我想买车险怎么选", "000001")

        saved = agent.store.save.call_args.args[0]
        self.assertEqual(saved.slots.get("energy_type"), "new_energy")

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
        saved = agent.store.save.call_args.args[0]
        self.assertEqual(saved.last_intent, "quote")
        self.assertEqual(steps[-1].action, "ask_follow_up")

    def test_cross_region_policy_question_uses_rag_with_source_and_no_pii_collection(self) -> None:
        store = MemoryStateStore()
        tools = CountingTools()
        retriever = FakeRetriever([{
            "id": "policy-region-01", "chunk_id": "policy-region-01", "chunk_index": 7, "rank": 1,
            "text": "异地购买的车险保单是否适用，应核对承保地区、车辆实际使用地及现行条款；跨地区理赔按保险公司流程确认。",
            "source_path": "knowledge-base/faq/policy-region.md", "score": 0.82, "rerank_score": 0.93,
            "metadata": {"category": "policy_rules", "status": "effective"},
        }])
        agent = AutoInsuranceReActAgent(
            store=store, user_store=MemoryUserStore(), tools=tools, retriever=retriever,
            intent_llm=FakeLLM(IntentClassifierTests._model_payload("query_policy")),
            advice_llm=DisabledLLM(),
            claim_entailment=TestClaimEntailment(),
        )

        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "llm"}):
            result = agent.run_detailed(
                "policy-region", "我问的是在老家买的保单，车现在长期在杭州开。", "000001"
            )

        self.assertEqual("knowledge_qa", result.decision_action)
        self.assertEqual("knowledge_qa", result.steps[-1].action)
        self.assertIn("policy-region-01", result.steps[-1].observation)
        self.assertIn("chunk_index=7", result.steps[-1].observation)
        self.assertNotRegex(result.steps[-1].observation, r"车牌|VIN|证件号|身份证")
        nodes = {event.get("node") for event in result.execution_trace if event.get("event") == "node_start"}
        self.assertTrue({"retrieve_knowledge", "verify_retrieval", "generate_plan_advice", "verify_citations"} <= nodes)
        self.assertNotIn("general_action", nodes)
        self.assertEqual(1, retriever.calls)
        self.assertEqual(0, sum(tools.calls.values()))
        saved = store.load("policy-region", "000001")
        self.assertEqual("knowledge_qa", saved.last_intent)
        self.assertEqual([], saved.missing_fields)

    def test_explicit_policy_lookup_keeps_transactional_clarification_path(self) -> None:
        store = MemoryStateStore()
        tools = CountingTools()
        retriever = FakeRetriever()
        agent = AutoInsuranceReActAgent(
            store=store, user_store=MemoryUserStore(), tools=tools, retriever=retriever,
            intent_llm=FakeLLM(IntentClassifierTests._model_payload("knowledge_qa")),
            advice_llm=DisabledLLM(),
            claim_entailment=TestClaimEntailment(),
        )

        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "llm"}):
            result = agent.run_detailed("policy-lookup", "帮我查我的保单状态", "000001")

        self.assertEqual("targeted_clarification", result.decision_action)
        self.assertEqual("ask_follow_up", result.steps[-1].action)
        self.assertRegex(result.steps[-1].observation, r"车牌|证件号|VIN")
        self.assertEqual(0, retriever.calls)
        saved = store.load("policy-lookup", "000001")
        self.assertEqual("query_policy", saved.last_intent)
        self.assertNotEqual([], saved.missing_fields)

    def test_invalid_intent_schema_is_degraded_in_trace_and_falls_back_safely(self) -> None:
        invalid = {**IntentClassifierTests._model_payload("knowledge_qa"), "raw_secret": "drop-me"}
        intent_llm = EvidenceLLM([invalid])
        agent = AutoInsuranceReActAgent(
            store=MemoryStateStore(), user_store=MemoryUserStore(), tools=CountingTools(),
            retriever=FakeRetriever(), intent_llm=intent_llm, advice_llm=DisabledLLM(),
        )
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "llm"}):
            result = agent.run_detailed("intent-schema-trace", "请解释车险保障范围", "000001")

        event = next(
            item for item in result.execution_trace
            if item.get("event") == "llm_invocation" and item.get("node") == "intent_llm"
        )
        self.assertEqual("degraded", event["status"])
        self.assertTrue(event["success"])
        self.assertFalse(event["schema_valid"])
        self.assertEqual("intent_schema_invalid", event["fallback_reason"])
        self.assertEqual("intent_keys", event["schema_failure_code"])
        self.assertNotIn("drop-me", json.dumps(result.execution_trace))
        self.assertNotEqual("quote", result.decision_action)


if __name__ == "__main__":
    unittest.main()
