from __future__ import annotations

import unittest
from types import SimpleNamespace

from services.agent.agent_core.quote_flow import (
    ConfirmationKind,
    QuoteStage,
    decide_after_precheck,
    decide_after_tool_result,
    digest_for,
    reduce_quote_turn,
)
from services.agent.agent_core.slot_filling import SlotFillResult, parse_slot_turn


def complete_slots() -> dict[str, str]:
    return {
        "plate_no": "沪A12345",
        "vin": "LSVNV2182E1234567",
        "owner_name": "张三",
        "id_no": "110101199001011234",
        "areaCode": "440100",
        "coverage_plan": "standard_family",
        "vehicle_bound": "true",
    }


def reduce(*, stage: str = "", active: str = "quote", pending=None, slots=None, turn=None, intent="needs_clarification"):
    return reduce_quote_turn(
        active_process=active,
        quote_stage=stage,
        pending_confirmation=pending or {},
        pending_action="",
        slots=slots or {},
        slot_result=turn or SlotFillResult(),
        intent_name=intent,
    )


class QuoteStateMachineBranchTests(unittest.TestCase):
    def test_top_level_routes_and_cancellation(self) -> None:
        self.assertEqual(reduce(turn=SlotFillResult(errors=["城市错误"])).action, "ask_follow_up")
        self.assertEqual(reduce(stage=QuoteStage.COLLECTING_QUOTE_DATA.value, turn=parse_slot_turn("取消")).action, "cancelled")
        self.assertEqual(reduce(active="", intent="plan_advice").action, "pass")
        self.assertEqual(reduce(stage="", active="quote").action, "ask_confirmation")
        self.assertEqual(reduce(stage=QuoteStage.MANUAL_HANDOFF.value).action, "manual_handoff")
        self.assertEqual(reduce(stage=QuoteStage.AWAITING_SENSITIVE_CONFIRMATION.value, slots=complete_slots()).action, "ask_confirmation")
        self.assertEqual(reduce(stage=QuoteStage.PRECHECKING.value).action, "run_precheck")
        self.assertEqual(reduce(stage=QuoteStage.AWAITING_SUBMIT_CONFIRMATION.value, slots=complete_slots()).action, "ask_confirmation")
        self.assertEqual(reduce(stage=QuoteStage.SUBMITTING.value).action, "submit_quote")
        self.assertEqual(reduce(stage="unknown").action, "pass")

    def test_collection_routes_missing_vehicle_and_bind(self) -> None:
        missing = reduce(stage=QuoteStage.COLLECTING_VEHICLE.value, slots={"plate_no": "沪A12345"})
        self.assertEqual(missing.required_fields, ["vin"])
        bind = reduce(
            stage=QuoteStage.COLLECTING_VEHICLE.value,
            slots={"plate_no": "沪A12345", "vin": "LSVNV2182E1234567"},
        )
        self.assertEqual(bind.tool_name, "bind_vehicle")

    def test_confirmation_denials_non_confirm_and_unknown_kind(self) -> None:
        slots = complete_slots()
        cases = [
            (ConfirmationKind.QUOTE_ENTRY.value, ["coverage_plan"], "cancelled"),
            (ConfirmationKind.SENSITIVE_FIELDS.value, ["owner_name", "id_no", "plate_no", "vin", "areaCode"], "ask_follow_up"),
            (ConfirmationKind.QUOTE_SUBMIT.value, ["plate_no", "vin", "owner_name", "id_no", "areaCode", "coverage_plan"], "ask_follow_up"),
        ]
        for kind, fields, expected in cases:
            with self.subTest(kind=kind):
                pending = {"kind": kind, "digest": digest_for(slots, fields), "fields": ",".join(fields)}
                decision = reduce(stage=QuoteStage.ENTRY_CONFIRMATION.value, pending=pending, slots=slots, turn=parse_slot_turn("不确认"))
                self.assertEqual(decision.action, expected)

        pending = {"kind": ConfirmationKind.SENSITIVE_FIELDS.value, "digest": digest_for(slots, ["owner_name"]), "fields": "owner_name"}
        self.assertEqual(reduce(stage=QuoteStage.AWAITING_SENSITIVE_CONFIRMATION.value, pending=pending, slots=slots, turn=parse_slot_turn("稍后" )).action, "ask_confirmation")
        unknown = {"kind": "unknown", "digest": digest_for(slots, []), "fields": ""}
        self.assertEqual(reduce(stage="unknown", pending=unknown, slots=slots, turn=parse_slot_turn("确认")).action, "pass")

    def test_entry_confirmation_with_vehicle_fields_binds_immediately(self) -> None:
        slots = {"plate_no": "沪A12345", "vin": "LSVNV2182E1234567"}
        fields = ["coverage_plan", "recommended_plan_code"]
        pending = {"kind": ConfirmationKind.QUOTE_ENTRY.value, "digest": digest_for(slots, fields), "fields": ",".join(fields)}
        decision = reduce(stage=QuoteStage.ENTRY_CONFIRMATION.value, pending=pending, slots=slots, turn=parse_slot_turn("确认"))
        self.assertEqual(decision.action, "bind_vehicle")

    def test_tool_result_branches(self) -> None:
        slots = complete_slots()
        failed_bind = decide_after_tool_result("bind_vehicle", SimpleNamespace(success=False, name="bind_vehicle", data={}), slots)
        self.assertEqual(failed_bind.action, "ask_follow_up")
        self.assertEqual(decide_after_tool_result("unknown", SimpleNamespace(success=False, name="unknown", data={}), slots).action, "pass")

        retry = decide_after_tool_result("quote", SimpleNamespace(success=False, name="quote_retry", data={}), slots)
        self.assertEqual(retry.action, "retry_quote")
        retry_by_action = decide_after_tool_result("quote", SimpleNamespace(success=False, name="quote", data={"next_action": "retry_quote"}), slots)
        self.assertEqual(retry_by_action.action, "retry_quote")
        manual = decide_after_tool_result("quote", SimpleNamespace(success=False, name="quote_manual_fallback", data={}), slots)
        self.assertEqual(manual.action, "manual_handoff")
        manual_by_action = decide_after_tool_result("quote", SimpleNamespace(success=False, name="quote", data={"next_action": "transfer_manual"}), slots)
        self.assertEqual(manual_by_action.action, "manual_handoff")
        repair = decide_after_tool_result("quote", SimpleNamespace(success=False, name="quote", data={}, observation="请修正"), slots)
        self.assertEqual(repair.action, "repairing")

    def test_precheck_branches(self) -> None:
        slots = complete_slots()
        cases = [
            (SimpleNamespace(blocking=False), "ask_confirmation"),
            (SimpleNamespace(blocking=True, status="need_user_confirm", next_action="", user_message="确认"), "ask_confirmation"),
            (SimpleNamespace(blocking=True, status="auto_repairable", next_action="", user_message="修正"), "repairing"),
            (SimpleNamespace(blocking=True, status="", next_action="repair_plan", user_message="修正"), "repairing"),
            (SimpleNamespace(blocking=True, status="manual_fallback", next_action="", user_message="人工"), "manual_handoff"),
            (SimpleNamespace(blocking=True, status="", next_action="transfer_manual", user_message="人工"), "manual_handoff"),
            (SimpleNamespace(blocking=True, status="blocked", next_action="collect_fields", user_message="补参"), "ask_follow_up"),
        ]
        for precheck, expected in cases:
            with self.subTest(expected=expected, precheck=precheck):
                self.assertEqual(decide_after_precheck(precheck, slots).action, expected)


if __name__ == "__main__":
    unittest.main()
