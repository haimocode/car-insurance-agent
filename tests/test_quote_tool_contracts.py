from __future__ import annotations

import unittest

from services.agent.agent_core.react_agent import AutoInsuranceReActAgent
from services.agent.agent_core.state import SessionState
from services.agent.agent_core.tools import BusinessToolRegistry, ToolCall


def base_state(plan: str) -> SessionState:
    return SessionState(
        session_id="plan",
        slots={
            "plate_no": "沪A12345",
            "vin": "LSVNV2182E1234567",
            "owner_name": "张三",
            "id_no": "110101199001011234",
            "areaCode": "440100",
            "coverage_plan": plan,
            "sensitive_fields_confirmed": "true",
            "quote_request_digest": "digest-a",
        },
    )


class QuoteToolContractTests(unittest.TestCase):
    def test_risk_list_changes_with_canonical_plan(self) -> None:
        basic = AutoInsuranceReActAgent._build_quote_request(base_state("basic"))
        standard = AutoInsuranceReActAgent._build_quote_request(base_state("standard_family"))
        tpl = AutoInsuranceReActAgent._build_quote_request(base_state("vehicle_damage+tpl_300w"))

        basic_codes = [risk["riskCode"] for risk in basic["requestData"]["riskList"]]
        standard_codes = [risk["riskCode"] for risk in standard["requestData"]["riskList"]]
        tpl_codes = [risk["riskCode"] for risk in tpl["requestData"]["riskList"]]

        self.assertEqual(basic_codes, ["PCR04"])
        self.assertIn("DEMO_CAR_DAMAGE", standard_codes)
        self.assertIn("DEMO_THIRD_PARTY", tpl_codes)
        self.assertGreater(len(standard_codes), len(basic_codes))

    def test_quote_tool_duplicate_digest_returns_existing_quote(self) -> None:
        state = base_state("standard_family")
        request = AutoInsuranceReActAgent._build_quote_request(state)
        slots = dict(state.slots)
        slots["quote_request"] = request
        registry = BusinessToolRegistry()
        first = registry.call(ToolCall("quote", dict(slots)), {})
        duplicate_slots = dict(slots)
        duplicate_slots.update(first.data)
        duplicate_slots["quote_submitted_digest"] = "digest-a"

        duplicate = registry.call(ToolCall("quote", duplicate_slots), {})

        self.assertTrue(first.success)
        self.assertTrue(duplicate.success)
        self.assertEqual(duplicate.name, "quote_idempotent")
        self.assertEqual(duplicate.data["quote_id"], first.data["quote_id"])

    def test_quote_premium_and_number_change_with_adjusted_risks(self) -> None:
        state = base_state("standard_family")
        first_request = AutoInsuranceReActAgent._build_quote_request(state)
        first = BusinessToolRegistry().call(ToolCall("quote", {**state.slots, "quote_request": first_request}), {})

        adjusted = base_state("standard_family")
        adjusted.slots["canonical_plan"] = {
            "coverages": [
                {"code": "compulsory", "name": "交强险", "amount": 122_000},
                {"code": "vehicle_damage", "name": "车损险"},
                {"code": "third_party", "name": "三者险", "amount": 5_000_000},
                {"code": "road_rescue", "name": "道路救援服务"},
            ],
            "version": 2,
        }
        adjusted.slots["quote_request_digest"] = "digest-b"
        adjusted_request = AutoInsuranceReActAgent._build_quote_request(adjusted)
        second = BusinessToolRegistry().call(ToolCall("quote", {**adjusted.slots, "quote_request": adjusted_request}), {})

        self.assertNotEqual(first.data["quote_id"], second.data["quote_id"])
        self.assertNotEqual(first.data["quote_total_premium"], second.data["quote_total_premium"])


if __name__ == "__main__":
    unittest.main()
