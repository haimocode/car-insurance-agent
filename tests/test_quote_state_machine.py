from __future__ import annotations

import unittest

from services.agent.agent_core.quote_flow import (
    ConfirmationKind,
    QuoteStage,
    digest_for,
    reduce_quote_turn,
)
from services.agent.agent_core.slot_filling import SlotFillResult, parse_slot_turn


class QuoteStateMachineTests(unittest.TestCase):
    def test_sensitive_confirmation_displays_only_masked_summary(self) -> None:
        slots = {
            "plate_no": "沪A12345",
            "vin": "LSVNV2182E1234567",
            "owner_name": "张三",
            "id_no": "110101199001011234",
            "areaCode": "440100",
            "coverage_plan": "standard_family",
            "vehicle_bound": "true",
        }

        decision = reduce_quote_turn(
            active_process="quote",
            quote_stage=QuoteStage.COLLECTING_QUOTE_DATA.value,
            pending_confirmation={},
            pending_action="",
            slots=slots,
            slot_result=SlotFillResult(),
            intent_name="needs_clarification",
        )

        self.assertEqual(decision.action, "ask_confirmation")
        self.assertIn("证件=110101********1234", decision.message)
        self.assertNotIn(slots["id_no"], decision.message)
        self.assertNotIn(slots["vin"], decision.message)

    def test_quote_entry_confirmation_starts_collection(self) -> None:
        decision = reduce_quote_turn(
            active_process="",
            quote_stage="",
            pending_confirmation={},
            pending_action="",
            slots={},
            slot_result=parse_slot_turn("我要正式报价"),
            intent_name="quote",
        )

        self.assertEqual(decision.action, "ask_confirmation")
        self.assertEqual(decision.confirmation["kind"], ConfirmationKind.QUOTE_ENTRY.value)

        confirm = reduce_quote_turn(
            active_process="quote",
            quote_stage=QuoteStage.ENTRY_CONFIRMATION.value,
            pending_confirmation=decision.confirmation,
            pending_action="formal_quote",
            slots={},
            slot_result=parse_slot_turn("确认"),
            intent_name="confirm",
        )

        self.assertEqual(confirm.action, "ask_follow_up")
        self.assertEqual(confirm.updates["quote_stage"], QuoteStage.COLLECTING_VEHICLE.value)

    def test_sensitive_confirmation_is_invalidated_by_field_change(self) -> None:
        slots = {
            "plate_no": "沪A12345",
            "vin": "LSVNV2182E1234567",
            "owner_name": "张三",
            "id_no": "110101199001011234",
            "areaCode": "440100",
            "coverage_plan": "standard_family",
            "vehicle_bound": "true",
        }
        pending = {
            "kind": ConfirmationKind.SENSITIVE_FIELDS.value,
            "digest": digest_for(slots, ["owner_name", "id_no", "plate_no", "vin", "areaCode"]),
            "fields": "owner_name,id_no,plate_no,vin,areaCode",
        }
        changed = dict(slots)
        changed["areaCode"] = "440300"

        decision = reduce_quote_turn(
            active_process="quote",
            quote_stage=QuoteStage.AWAITING_SENSITIVE_CONFIRMATION.value,
            pending_confirmation=pending,
            pending_action="",
            slots=changed,
            slot_result=parse_slot_turn("改成深圳"),
            intent_name="needs_clarification",
        )

        self.assertEqual(decision.action, "ask_confirmation")
        self.assertEqual(decision.confirmation["kind"], ConfirmationKind.SENSITIVE_FIELDS.value)
        self.assertNotEqual(decision.confirmation["digest"], pending["digest"])

    def test_submit_confirmation_reuses_existing_quote(self) -> None:
        slots = {
            "plate_no": "沪A12345",
            "vin": "LSVNV2182E1234567",
            "owner_name": "张三",
            "id_no": "110101199001011234",
            "areaCode": "440100",
            "coverage_plan": "standard_family",
            "quote_id": "QUOTE-1",
        }
        digest = digest_for(slots, ["plate_no", "vin", "owner_name", "id_no", "areaCode", "coverage_plan"])
        slots["quote_submitted_digest"] = digest

        decision = reduce_quote_turn(
            active_process="quote",
            quote_stage=QuoteStage.AWAITING_SUBMIT_CONFIRMATION.value,
            pending_confirmation={
                "kind": ConfirmationKind.QUOTE_SUBMIT.value,
                "digest": digest,
                "fields": "plate_no,vin,owner_name,id_no,areaCode,coverage_plan",
            },
            pending_action="",
            slots=slots,
            slot_result=parse_slot_turn("确认"),
            intent_name="confirm",
        )

        self.assertEqual(decision.action, "quoted")
        self.assertIn("不会重复调用报价", decision.message)

    def test_deny_submit_returns_to_data_collection(self) -> None:
        decision = reduce_quote_turn(
            active_process="quote",
            quote_stage=QuoteStage.AWAITING_SUBMIT_CONFIRMATION.value,
            pending_confirmation={
                "kind": ConfirmationKind.QUOTE_SUBMIT.value,
                "digest": digest_for({}, []),
                "fields": "",
            },
            pending_action="",
            slots={},
            slot_result=parse_slot_turn("不确认"),
            intent_name="deny",
        )

        self.assertEqual(decision.action, "ask_follow_up")
        self.assertEqual(decision.updates["quote_stage"], QuoteStage.COLLECTING_QUOTE_DATA.value)


if __name__ == "__main__":
    unittest.main()
