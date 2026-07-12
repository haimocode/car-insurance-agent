from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

from services.agent.agent_core.quote_validation import validate_quote_request
from services.agent.agent_core.tools import BusinessToolRegistry, ToolCall


def valid_slots() -> dict:
    return {
        "sensitive_fields_confirmed": "true",
        "quote_request": {
            "requestData": {
                "carInfo": {"areaCode": "440100", "licenceNo": "TEST-PLATE", "vin": "LSVNV2182E1234567"},
                "stakeholderList": [{"name": "Test User", "credentialNo": "110101199001011234"}],
                "riskList": [{
                    "riskCode": "PCR04",
                    "kindItemList": [{"kindCode": "PCR040101"}],
                }],
            }
        },
    }


def remove_field(slots: dict, field_name: str) -> None:
    request_data = slots["quote_request"]["requestData"]
    if field_name == "riskList":
        request_data["riskList"] = []
    elif field_name == "stakeholderList":
        request_data["stakeholderList"] = []
    elif field_name.startswith("carInfo."):
        request_data["carInfo"].pop(field_name.split(".", 1)[1], None)
    elif field_name.startswith("stakeholderList."):
        request_data["stakeholderList"][0].pop(field_name.split(".", 1)[1], None)


class QuoteValidationTests(unittest.TestCase):
    def test_failure_handoff_business_branch_coverage_is_above_ninety_percent(self) -> None:
        fixture = Path(__file__).parent / "fixtures" / "failure_handoff_badcases.jsonl"
        cases = [json.loads(line) for line in fixture.read_text(encoding="utf-8").splitlines()]
        actual: dict[str, tuple[str, str]] = {}

        missing = valid_slots()
        remove_field(missing, "carInfo.areaCode")
        result = validate_quote_request(missing)
        actual["missing_input"] = (result.status, result.next_action)

        ocr = valid_slots()
        ocr["ocr_fields"] = {"vin": {"value": "<vin>", "confidence": 0.70, "confirmed": False}}
        result = validate_quote_request(ocr)
        actual["ocr_confirm"] = (result.status, result.next_action)

        amount = valid_slots()
        amount["quote_request"]["requestData"]["riskList"] = [{
            "riskCode": "DEMO_THIRD_PARTY", "kindItemList": [{"sumAmount": 4_000_000}],
        }]
        result = validate_quote_request(amount)
        actual["amount_repair"] = (result.status, result.next_action)

        registry = BusinessToolRegistry()
        retry = valid_slots()
        retry.update({"simulate_quote_failure": "true", "simulate_failure_code": "QUOTE_SYSTEM_RETRYABLE"})
        tool_result = registry.call(ToolCall("quote", retry), {})
        actual["system_retry"] = (tool_result.data["quote_status"], tool_result.data["next_action"])

        fatal = valid_slots()
        fatal.update({"simulate_quote_failure": "true", "simulate_failure_code": "QUOTE_SYSTEM_FATAL"})
        tool_result = registry.call(ToolCall("quote", fatal), {})
        actual["fatal_handoff"] = (tool_result.data["quote_status"], tool_result.data["next_action"])

        tool_result = registry.call(ToolCall("quote", valid_slots()), {})
        actual["quote_success"] = (tool_result.data["quote_status"], tool_result.data["next_action"])

        hits = sum(
            actual[case["case_id"]] == (case["expected_status"], case["expected_action"])
            for case in cases
        )
        coverage = hits / len(cases)
        self.assertGreaterEqual(coverage, 0.90)
        self.assertEqual(coverage, 1.0)

    def test_missing_field_replay_recall_is_above_ninety_percent(self) -> None:
        fixture = Path(__file__).parent / "fixtures" / "missing_field_badcases.jsonl"
        expected_total = 0
        hit_total = 0
        for line in fixture.read_text(encoding="utf-8").splitlines():
            case = json.loads(line)
            slots = valid_slots()
            for field_name in case["missing_fields"]:
                remove_field(slots, field_name)
            result = validate_quote_request(slots)
            expected = set(case["missing_fields"])
            actual = set(result.failed_fields)
            expected_total += len(expected)
            hit_total += len(expected & actual)
        recall = hit_total / expected_total

        self.assertGreaterEqual(recall, 0.90)
        self.assertEqual(recall, 1.0)

    def test_ocr_low_confidence_and_sensitive_fields_require_confirmation(self) -> None:
        slots = valid_slots()
        slots["ocr_fields"] = {
            "vin": {"value": "LSVNV2182E1234567", "confidence": 0.86, "confirmed": False},
            "id_no": {"value": "<id_no>", "confidence": 0.99, "confirmed": False},
        }
        result = validate_quote_request(slots)

        self.assertEqual(result.status, "need_user_confirm")
        self.assertEqual(set(result.confirm_fields), {"vin", "id_no"})

    def test_user_vehicle_tax_is_rejected(self) -> None:
        slots = valid_slots()
        slots["quote_request"]["requestData"]["vehicleTaxation"] = {"sumTaxAmount": 1}

        result = validate_quote_request(slots)

        self.assertEqual(result.reason_code, "VEHICLE_TAX_NOT_USER_EDITABLE")
        self.assertTrue(result.blocking)

    def test_invalid_third_party_amount_requires_plan_repair(self) -> None:
        slots = valid_slots()
        slots["quote_request"]["requestData"]["riskList"] = [{
            "riskCode": "DEMO_THIRD_PARTY",
            "kindItemList": [{"sumAmount": 4_000_000}],
        }]

        result = validate_quote_request(slots)

        self.assertEqual(result.status, "auto_repairable")
        self.assertEqual(result.next_action, "repair_plan")

    def test_retry_once_then_manual_fallback(self) -> None:
        registry = BusinessToolRegistry()
        first = valid_slots()
        first.update({"simulate_quote_failure": "true", "simulate_failure_code": "QUOTE_SYSTEM_RETRYABLE"})
        first_result = registry.call(ToolCall("quote", first), {})

        second = copy.deepcopy(first)
        second["quote_retry_count"] = "1"
        second_result = registry.call(ToolCall("quote", second), {})

        self.assertEqual(first_result.data["next_action"], "retry_quote")
        self.assertEqual(second_result.data["next_action"], "transfer_manual")

    def test_successful_quote_guides_user_to_order(self) -> None:
        result = BusinessToolRegistry().call(ToolCall("quote", valid_slots()), {})

        self.assertTrue(result.success)
        self.assertEqual(result.data["quote_precheck_status"], "passed")
        self.assertEqual(result.data["next_action"], "guide_to_order")


if __name__ == "__main__":
    unittest.main()
