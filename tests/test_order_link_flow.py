from __future__ import annotations

import os
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from services.agent.agent_core.quote_flow import stable_order_digest
from services.agent.agent_core.quote_plan import canonical_request_digest, ensure_canonical_plan
from services.agent.agent_core.react_agent import AutoInsuranceReActAgent
from services.agent.agent_core.state import SessionState
from services.agent.agent_core.tools import BusinessToolRegistry, ToolCall, ToolResult
from tests.helpers.quote_test_utils import CountingTools, DisabledLLM, FakeRetriever, MemoryStateStore, MemoryUserStore


def valid_quoted_state(session_id: str = "order") -> SessionState:
    slots = {
        "plate_no": "沪A12345",
        "vin": "LSVNV2182E1234567",
        "owner_name": "张三",
        "id_no": "110101199001011234",
        "areaCode": "440100",
        "vehicle_bound": "true",
        "quote_status": "success",
        "quote_id": "WBMK-DEMO-VALIDQUOTE",
        "quote_no": "WBMK-DEMO-VALIDQUOTE",
        "carrier": "WBMK1000000",
        "quote_total_premium": "1955",
        "quote_expired_time": (datetime.now() + timedelta(hours=2)).strftime("%Y%m%d%H%M%S"),
    }
    plan = ensure_canonical_plan(slots)
    request_digest = canonical_request_digest(slots)
    slots["quote_request_digest"] = request_digest
    slots["quote_submitted_digest"] = request_digest
    slots["current_quote_snapshot"] = {
        "version": int(plan["version"]),
        "plan_version": str(plan["version"]),
        "plan_digest": plan["digest"],
        "request_digest": request_digest,
        "quote_id": slots["quote_id"],
        "quote_no": slots["quote_no"],
        "quote_status": "success",
        "carrier": slots["carrier"],
        "expiry": slots["quote_expired_time"],
        "premium": slots["quote_total_premium"],
    }
    return SessionState(session_id=session_id, active_process="quote", quote_stage="quoted", slots=slots)


def agent_with_state(state: SessionState, tools: BusinessToolRegistry | None = None):
    store = MemoryStateStore(state)
    user_store = MemoryUserStore()
    tool_registry = tools or CountingTools()
    agent = AutoInsuranceReActAgent(
        store=store,
        user_store=user_store,
        tools=tool_registry,
        retriever=FakeRetriever(),
        advice_llm=DisabledLLM(),
    )
    return agent, store, user_store, tool_registry


class RetryableOrderTools(CountingTools):
    def __init__(self, *, recover: bool) -> None:
        super().__init__()
        self.recover = recover
        self.failures = 0

    def _create_order_link(self, slots):
        if self.failures < (1 if self.recover else 2):
            self.failures += 1
            return ToolResult(
                name="create_order_link_retryable",
                observation="Temporary order-link outage.",
                data={"order_link_status": "retryable_failed", "next_action": "retry_order_link"},
                success=False,
            )
        return super()._create_order_link(slots)


class OrderLinkFlowTests(unittest.TestCase):
    def test_exact_phrase_creates_link_for_current_final_plan(self) -> None:
        agent, store, user_store, tools = agent_with_state(valid_quoted_state("exact"))
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            steps = agent.run("exact", "好 就这个吧给我发送投保链接", "100001")

        state = store.load("exact")
        self.assertEqual(tools.calls["create_order_link"], 1)
        self.assertEqual(state.quote_stage, "order_link_ready")
        self.assertIn("order/t/", state.slots["order_link"])
        self.assertNotIn(state.slots["quote_id"], state.slots["order_link"])
        trace_text = "\n".join(item["observation"] for item in state.trace)
        self.assertNotIn(state.slots["vin"], trace_text)
        self.assertNotIn(state.slots["id_no"], trace_text)
        self.assertNotIn("idempotency_key", trace_text)
        self.assertNotIn("order_link_token", user_store.load("100001").slots)
        self.assertIn("tool_call:create_order_link", [step.action for step in steps])
        self.assertNotIn("order/t/", str(state.trace))
        self.assertIn("<order_link>", str(state.trace))

    def test_confirm_plan_phrase_creates_link(self) -> None:
        agent, store, _, tools = agent_with_state(valid_quoted_state("confirm-plan"))
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            agent.run("confirm-plan", "确定方案", "100001")

        self.assertEqual(tools.calls["create_order_link"], 1)
        self.assertEqual(store.load("confirm-plan").quote_stage, "order_link_ready")

    def test_bare_link_request_requires_next_turn_confirmation(self) -> None:
        agent, store, _, tools = agent_with_state(valid_quoted_state("bare-link"))
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            first = agent.run("bare-link", "发投保链接", "100001")
            self.assertEqual(tools.calls["create_order_link"], 0)
            self.assertEqual(store.load("bare-link").quote_stage, "awaiting_final_plan_confirmation")
            self.assertIn("ask_confirmation", [step.action for step in first])
            agent.run("bare-link", "确认", "100001")

        self.assertEqual(tools.calls["create_order_link"], 1)
        self.assertEqual(store.load("bare-link").quote_stage, "order_link_ready")

    def test_bare_confirm_has_no_side_effect_in_quoted(self) -> None:
        agent, store, _, tools = agent_with_state(valid_quoted_state("bare-confirm"))
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            agent.run("bare-confirm", "确认", "100001")

        self.assertEqual(tools.calls["create_order_link"], 0)
        self.assertEqual(store.load("bare-confirm").quote_stage, "quoted")

    def test_qa_patch_and_requote_do_not_create_link(self) -> None:
        agent, store, _, tools = agent_with_state(valid_quoted_state("guards"))
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            agent.run("guards", "车损不用买吗？", "100001")
            self.assertEqual(tools.calls["create_order_link"], 0)
            agent.run("guards", "去掉车损险", "100001")
            self.assertEqual(tools.calls["create_order_link"], 0)
            self.assertEqual(store.load("guards").quote_stage, "awaiting_patch_confirmation")

    def test_pending_link_confirmation_can_be_interrupted_by_qa_or_patch(self) -> None:
        for message, expected_stage in [("车损险保什么？", "quoted"), ("去掉车损险", "awaiting_patch_confirmation")]:
            with self.subTest(message=message):
                state = valid_quoted_state(f"interrupt-{expected_stage}")
                agent, store, _, tools = agent_with_state(state)
                with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
                    agent.run(state.session_id, "发投保链接", "100001")
                    agent.run(state.session_id, message, "100001")
                self.assertEqual(tools.calls["create_order_link"], 0)
                self.assertEqual(store.load(state.session_id).quote_stage, expected_stage)

    def test_mixed_patch_and_link_fails_closed(self) -> None:
        state = valid_quoted_state("mixed-order")
        agent, store, _, tools = agent_with_state(state)
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            steps = agent.run("mixed-order", "去掉车损险并确认方案，给我投保链接", "100001")

        self.assertEqual(tools.calls["create_order_link"], 0)
        self.assertEqual(store.load("mixed-order").quote_stage, "quoted")
        self.assertIn("避免误下单", steps[-1].observation)

    def test_pending_link_can_be_cancelled(self) -> None:
        state = valid_quoted_state("cancel-order")
        agent, store, _, tools = agent_with_state(state)
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            agent.run("cancel-order", "发投保链接", "100001")
            steps = agent.run("cancel-order", "取消", "100001")

        self.assertEqual(tools.calls["create_order_link"], 0)
        self.assertEqual(store.load("cancel-order").quote_stage, "quoted")
        self.assertIn("已取消创建投保链接", steps[-1].observation)

    def test_ready_link_supports_qa_and_is_superseded_by_patch(self) -> None:
        state = valid_quoted_state("ready-follow-up")
        agent, store, _, tools = agent_with_state(state)
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            agent.run("ready-follow-up", "确定方案", "100001")
            qa = agent.run("ready-follow-up", "车损险保什么？", "100001")
            self.assertEqual(store.load("ready-follow-up").quote_stage, "order_link_ready")
            self.assertIn("当前版本包含", qa[-1].observation)
            agent.run("ready-follow-up", "三者险 500万", "100001")

        current = store.load("ready-follow-up")
        self.assertEqual(tools.calls["create_order_link"], 1)
        self.assertEqual(current.quote_stage, "awaiting_submit_confirmation")
        self.assertEqual(current.slots["order_link_status"], "superseded")
        self.assertNotIn("order_link_final_digest", current.slots)

    def test_invalid_current_snapshot_never_calls_tool(self) -> None:
        scenarios = {
            "no_quote": lambda s: s.slots.pop("current_quote_snapshot"),
            "manual_quote_id": lambda s: s.slots.pop("current_quote_snapshot"),
            "expired": lambda s: s.slots["current_quote_snapshot"].update({"expiry": "20200101000000"}),
            "bad_expiry": lambda s: s.slots["current_quote_snapshot"].update({"expiry": "not-a-time"}),
            "version_mismatch": lambda s: s.slots["current_quote_snapshot"].update({"version": 99}),
            "digest_mismatch": lambda s: s.slots["current_quote_snapshot"].update({"plan_digest": "bad"}),
            "request_mismatch": lambda s: s.slots.update({"quote_submitted_digest": "bad"}),
        }
        for name, mutate in scenarios.items():
            with self.subTest(name=name):
                state = valid_quoted_state(name)
                if name == "manual_quote_id":
                    state.slots["quote_id"] = "QUOTE-MANUAL"
                mutate(state)
                agent, _, _, tools = agent_with_state(state)
                with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
                    agent.run(name, "好 就这个吧给我发送投保链接", "100001")
                self.assertEqual(tools.calls["create_order_link"], 0)

    def test_repeated_tool_calls_are_idempotent_and_new_version_gets_new_link(self) -> None:
        registry = BusinessToolRegistry()
        state = valid_quoted_state("tool-idem")
        digest_payload = {
            "quote_id": state.slots["quote_id"],
            "carrier": state.slots["carrier"],
            "plan_version": "1",
            "plan_digest": state.slots["canonical_plan"]["digest"],
            "request_digest": state.slots["quote_request_digest"],
            "expiry": state.slots["quote_expired_time"],
        }
        base_digest = stable_order_digest(digest_payload)
        base_args = {**digest_payload, "final_quote_digest": base_digest, "idempotency_key": f"order-link:{base_digest}"}
        first = registry.call(ToolCall("create_order_link", base_args), {})
        second = registry.call(ToolCall("create_order_link", base_args), {})
        new_payload = dict(digest_payload, plan_version="2")
        new_digest = stable_order_digest(new_payload)
        new_version = {**new_payload, "final_quote_digest": new_digest, "idempotency_key": f"order-link:{new_digest}"}
        third = registry.call(ToolCall("create_order_link", new_version), {})

        self.assertEqual(first.data["order_link"], second.data["order_link"])
        self.assertNotEqual(first.data["order_link"], third.data["order_link"])

    def test_tool_rejects_missing_fields_defaults_pii_and_bad_expiry(self) -> None:
        registry = BusinessToolRegistry()
        missing = registry.call(ToolCall("create_order_link", {}), {"quote_id": "SHOULD_NOT_DEFAULT"})
        self.assertFalse(missing.success)
        self.assertEqual(missing.data["order_link_status"], "invalid_request")

        state = valid_quoted_state("contract")
        args = {
            "quote_id": state.slots["quote_id"],
            "carrier": state.slots["carrier"],
            "plan_version": "1",
            "plan_digest": state.slots["canonical_plan"]["digest"],
            "request_digest": state.slots["quote_request_digest"],
            "expiry": "bad",
            "final_quote_digest": "digest",
            "idempotency_key": "order-link:digest",
            "id_no": state.slots["id_no"],
        }
        pii = registry.call(ToolCall("create_order_link", args), {})
        self.assertFalse(pii.success)
        args.pop("id_no")
        bad_expiry = registry.call(ToolCall("create_order_link", args), {})
        self.assertFalse(bad_expiry.success)

        valid_payload = {
            "quote_id": state.slots["quote_id"],
            "carrier": state.slots["carrier"],
            "plan_version": "1",
            "plan_digest": state.slots["canonical_plan"]["digest"],
            "request_digest": state.slots["quote_request_digest"],
            "expiry": state.slots["quote_expired_time"],
        }
        mismatch = registry.call(
            ToolCall("create_order_link", {**valid_payload, "final_quote_digest": "wrong", "idempotency_key": "order-link:wrong"}),
            {},
        )
        self.assertFalse(mismatch.success)
        self.assertEqual(mismatch.data["tool_error"], "digest_mismatch")

    def test_retry_once_then_success_or_manual_handoff(self) -> None:
        for recover, expected_stage, expected_calls in [(True, "order_link_ready", 2), (False, "manual_handoff", 2)]:
            with self.subTest(recover=recover):
                tools = RetryableOrderTools(recover=recover)
                state = valid_quoted_state(f"retry-{recover}")
                agent, store, _, _ = agent_with_state(state, tools)
                with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
                    agent.run(state.session_id, "好 就这个吧给我发送投保链接", "100001")
                self.assertEqual(tools.calls["create_order_link"], expected_calls)
                self.assertEqual(store.load(state.session_id).quote_stage, expected_stage)


if __name__ == "__main__":
    unittest.main()
