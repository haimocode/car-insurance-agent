from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ToolResult:
    name: str
    observation: str
    data: dict[str, str]
    success: bool = True


class InsuranceTools:
    def bind_vehicle(self, slots: dict[str, str]) -> ToolResult:
        return ToolResult(
            name="bind_vehicle",
            observation=f"Vehicle {slots.get('plate_no')} is bound to the current session.",
            data={"vehicle_bound": "true"},
        )

    def quote(self, slots: dict[str, str]) -> ToolResult:
        if slots.get("simulate_quote_failure") == "true":
            return ToolResult(
                name="quote",
                observation="Quote failed: carrier returned field validation error.",
                data={"last_failure_reason": "carrier_field_validation"},
                success=False,
            )

        return ToolResult(
            name="quote",
            observation="Generated quote candidates from cached fields and retrieved rules.",
            data={
                "quotes": "pingan:4380;picc:4520;cpic:4690",
                "quote_status": "success",
                "retrieval": "milvus_hnsw_top_k_8",
            },
        )

    def modify_plan(self, slots: dict[str, str]) -> ToolResult:
        plan = slots.get("coverage_plan", "vehicle_damage+tpl_300w")
        return ToolResult(
            name="modify_plan",
            observation=f"Coverage plan updated to {plan}; ready to re-quote without asking plate/id again.",
            data={"plan_confirmed": "true"},
        )

    def send_order_link(self, slots: dict[str, str]) -> ToolResult:
        carrier = slots.get("carrier", "pingan")
        return ToolResult(
            name="send_order_link",
            observation=f"Created demo order link for {carrier}.",
            data={"order_link": "https://example.com/auto-insurance/order/demo"},
        )

    def query_policy(self, slots: dict[str, str]) -> ToolResult:
        return ToolResult(
            name="query_policy",
            observation="Found demo policy with pending underwriting status.",
            data={"policy_no": "DEMO-POLICY-20260706", "policy_status": "pending_underwriting"},
        )
