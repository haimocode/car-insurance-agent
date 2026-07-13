from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from services.agent.agent_core.quote_plan import (
    apply_plan_patch,
    ensure_canonical_plan,
    format_quote_success,
    parse_plan_turn,
    readable_patch_confirmation,
    risk_list_for_plan,
    summarize_plan,
    update_need_profile,
)
from services.agent.agent_core.react_agent import AutoInsuranceReActAgent
from tests.helpers.quote_test_utils import CountingTools, DisabledLLM, FakeRetriever, MemoryStateStore, MemoryUserStore


class QuotePlanDerivationTests(unittest.TestCase):
    def test_default_no_budget_derives_safe_balanced_trial(self) -> None:
        slots = {"need_profile": {"energy": "fuel", "usage": ["city"]}}
        plan = ensure_canonical_plan(slots)

        self.assertIn("车损险", summarize_plan(plan))
        self.assertIn("三者险 300 万", summarize_plan(plan))
        self.assertTrue(any("未说明预算" in item for item in plan["assumptions"]))
        self.assertEqual(slots["plan_version"], "1")

    def test_profile_variants_change_coverages_deterministically(self) -> None:
        cheap = ensure_canonical_plan({"need_profile": {"budget": "cheap", "usage": ["city"]}})
        protection = ensure_canonical_plan({"need_profile": {"budget": "protection", "usage": ["highway"], "passenger": "frequent"}})
        passenger = ensure_canonical_plan({"need_profile": {"usage": ["family"], "passenger": "frequent"}})

        self.assertNotIn("车损险", summarize_plan(cheap))
        self.assertIn("三者险 500 万", summarize_plan(protection))
        self.assertIn("医保外用药责任险", summarize_plan(protection))
        self.assertIn("乘客座位险", summarize_plan(passenger))

    def test_risk_list_is_mapped_only_from_canonical_plan(self) -> None:
        plan = ensure_canonical_plan({"need_profile": {"budget": "protection", "usage": ["highway"]}})
        risks = risk_list_for_plan(plan)

        self.assertEqual(risks[0]["riskCode"], "PCR04")
        self.assertIn("DEMO_THIRD_PARTY", [risk["riskCode"] for risk in risks])

    def test_profile_parser_captures_usage_budget_passenger_and_preferences(self) -> None:
        slots: dict = {}
        profile = update_need_profile(slots, "新能源车，高速家庭用，经常载人，预算高保障，要车损、道路救援和医保外用药")

        self.assertEqual(profile["energy"], "new_energy")
        self.assertIn("highway", profile["usage"])
        self.assertIn("family", profile["usage"])
        self.assertEqual(profile["budget"], "protection")
        self.assertEqual(profile["passenger"], "frequent")
        self.assertIn("road_rescue", profile["preferences"])
        self.assertIn("medical_external", profile["preferences"])

        city_field_only: dict = {}
        update_need_profile(city_field_only, "投保城市代码：440100")
        self.assertNotIn("city", city_field_only.get("need_profile", {}).get("usage", []))

        explicit_medical = ensure_canonical_plan({"need_profile": {"preferences": ["medical_external"]}})
        self.assertIn("医保外用药责任险", summarize_plan(explicit_medical))

    def test_plan_parser_variants_and_legacy_migration(self) -> None:
        slots = {"coverage_plan": "enhanced_city"}
        migrated = ensure_canonical_plan(slots)
        self.assertIn("道路救援服务", summarize_plan(migrated))

        self.assertEqual(parse_plan_turn("", slots)["kind"], "none")
        self.assertEqual(parse_plan_turn("这是什么保障？", slots)["kind"], "qa")
        self.assertEqual(parse_plan_turn("随便改一下", slots)["kind"], "invalid")
        self.assertTrue(parse_plan_turn("太贵了，便宜点", slots)["lowering"])
        self.assertTrue(parse_plan_turn("最低配", slots)["lowering"])
        self.assertEqual(parse_plan_turn("三者险 300万", slots)["patch"]["ops"][0]["amount"], 3_000_000)
        self.assertEqual(parse_plan_turn("TPL 200m", slots)["patch"]["ops"][0]["amount"], 2_000_000)
        self.assertIn("v1", readable_patch_confirmation(slots, {"ops": [{"op": "add", "code": "vehicle_damage"}]}))

    def test_apply_patch_noop_undo_and_quote_delta_formatting(self) -> None:
        slots = {"coverage_plan": "basic"}
        first = ensure_canonical_plan(slots)
        same = apply_plan_patch(slots, {"type": "undo", "ops": [{"op": "undo"}]})
        self.assertEqual(same["digest"], first["digest"])

        apply_plan_patch(slots, {"type": "adjustment", "ops": [{"op": "minimum"}]})
        apply_plan_patch(slots, {"type": "adjustment", "ops": [{"op": "cheaper"}]})
        slots.update({"quote_total_premium": "1000", "quote_id": "Q1"})
        self.assertIn("当前版本", format_quote_success(slots, requote=True))


class QuotedAdjustmentTests(unittest.TestCase):
    def _agent_parts(self) -> tuple[AutoInsuranceReActAgent, MemoryStateStore, CountingTools, FakeRetriever]:
        store = MemoryStateStore()
        tools = CountingTools()
        retriever = FakeRetriever()
        agent = AutoInsuranceReActAgent(
            store=store,
            user_store=MemoryUserStore(),
            tools=tools,
            retriever=retriever,
            advice_llm=DisabledLLM(),
        )
        return agent, store, tools, retriever

    def _first_quote(self, agent: AutoInsuranceReActAgent, session_id: str = "adjust") -> None:
        turns = [
            "我要正式报价",
            "确认",
            "车牌沪A12345 VIN LSVNV2182E1234567",
            "姓名张三 身份证110101199001011234 广州",
            "确认",
            "确认",
        ]
        for turn in turns:
            agent.run(session_id, turn, "100001")

    def test_quoted_questions_do_not_call_quote_or_patch(self) -> None:
        agent, store, tools, retriever = self._agent_parts()
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            self._first_quote(agent)
            before_version = store.load("adjust").slots["plan_version"]
            steps = agent.run("adjust", "车损不用买吗？", "100001")

        self.assertEqual(store.load("adjust").quote_stage, "quoted")
        self.assertEqual(store.load("adjust").slots["plan_version"], before_version)
        self.assertEqual(tools.calls["quote"], 1)
        self.assertEqual(retriever.calls, 0)
        self.assertTrue(all(step.action != "tool_call:quote" for step in steps))

    def test_add_and_set_patch_requires_submit_confirmation_and_records_history(self) -> None:
        agent, store, tools, _ = self._agent_parts()
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            self._first_quote(agent, "tpl")
            steps = agent.run("tpl", "三者险 500万，加道路救援", "100001")
            self.assertEqual(tools.calls["quote"], 1)
            self.assertIn("ask_confirmation", [step.action for step in steps])
            agent.run("tpl", "确认", "100001")
            agent.run("tpl", "确认", "100001")

        state = store.load("tpl")
        self.assertEqual(tools.calls["quote"], 2)
        self.assertEqual(state.quote_stage, "quoted")
        self.assertEqual(state.slots["plan_version"], "2")
        self.assertEqual(len(state.slots["quote_history"]), 2)
        self.assertIn("500 万", summarize_plan(state.slots["canonical_plan"]))
        self.assertIn("道路救援服务", summarize_plan(state.slots["canonical_plan"]))
        self.assertNotIn("道路救援服务", state.slots["canonical_plan"]["omitted"])

    def test_lowering_patch_requires_gap_confirmation_before_requote(self) -> None:
        agent, store, tools, _ = self._agent_parts()
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            self._first_quote(agent, "lower")
            steps = agent.run("lower", "去掉车损险", "100001")
            self.assertEqual(store.load("lower").quote_stage, "awaiting_patch_confirmation")
            self.assertEqual(store.load("lower").slots["plan_version"], "1")
            self.assertIn("降低保障", steps[-1].observation)
            agent.run("lower", "确认", "100001")
            self.assertEqual(store.load("lower").quote_stage, "awaiting_submit_confirmation")
            self.assertEqual(store.load("lower").slots["plan_version"], "2")
            agent.run("lower", "确认", "100001")

        self.assertEqual(tools.calls["quote"], 2)
        self.assertNotIn("车损险", summarize_plan(store.load("lower").slots["canonical_plan"]))

    def test_compulsory_raise_clarifies_without_quote(self) -> None:
        agent, store, tools, _ = self._agent_parts()
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            self._first_quote(agent, "compulsory")
            steps = agent.run("compulsory", "交强险调高", "100001")

        self.assertEqual(tools.calls["quote"], 1)
        self.assertEqual(store.load("compulsory").quote_stage, "quoted")
        self.assertIn("商业三者险", steps[-1].observation)

    def test_undo_creates_new_version_and_restores_prior_plan(self) -> None:
        agent, store, tools, _ = self._agent_parts()
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            self._first_quote(agent, "undo")
            original_digest = store.load("undo").slots["canonical_plan"]["digest"]
            agent.run("undo", "三者险 500万", "100001")
            agent.run("undo", "确认", "100001")
            agent.run("undo", "撤销上一步", "100001")
            agent.run("undo", "确认", "100001")

        state = store.load("undo")
        self.assertEqual(tools.calls["quote"], 3)
        self.assertEqual(state.slots["plan_version"], "3")
        self.assertEqual(state.slots["canonical_plan"]["digest"], original_digest)
        self.assertEqual(len(state.slots["plan_history"]), 3)

    def test_failed_requote_preserves_previous_successful_snapshot(self) -> None:
        agent, store, tools, _ = self._agent_parts()
        with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
            self._first_quote(agent, "failed-requote")
            previous = dict(store.load("failed-requote").slots["current_quote_snapshot"])
            store.load("failed-requote").slots.update({"simulate_quote_failure": "true"})
            agent.run("failed-requote", "加道路救援", "100001")
            agent.run("failed-requote", "确认", "100001")

        state = store.load("failed-requote")
        self.assertEqual(tools.calls["quote"], 2)
        self.assertEqual(state.slots["current_quote_snapshot"], previous)
        self.assertNotEqual(state.quote_stage, "quoted")


if __name__ == "__main__":
    unittest.main()
