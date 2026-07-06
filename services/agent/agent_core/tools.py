from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ToolResult:
    name: str
    observation: str
    data: dict[str, str]


class InsuranceTools:
    def bind_vehicle(self, slots: dict[str, str]) -> ToolResult:
        missing = [name for name in ["plate_no", "vin", "owner_name"] if not slots.get(name)]
        if missing:
            return ToolResult(
                name="bind_vehicle",
                observation=f"车辆信息未完整，缺少字段：{', '.join(missing)}。",
                data={"missing": ",".join(missing)},
            )
        return ToolResult(
            name="bind_vehicle",
            observation="车辆信息已绑定，可进入报价。",
            data={"vehicle_bound": "true"},
        )

    def quote(self, slots: dict[str, str]) -> ToolResult:
        return ToolResult(
            name="quote",
            observation="已基于报价规则、产品需求、保司字段和历史失败原因生成 3 个报价候选。",
            data={
                "quotes": "平安产险:4380;人保财险:4520;太保产险:4690",
                "retrieval": "milvus_hnsw_top_k_8",
            },
        )

    def send_order_link(self, slots: dict[str, str]) -> ToolResult:
        carrier = slots.get("carrier", "平安产险")
        return ToolResult(
            name="send_order_link",
            observation=f"已为 {carrier} 生成演示下单链接。",
            data={"order_link": "https://example.com/auto-insurance/order/demo"},
        )

    def query_policy(self, slots: dict[str, str]) -> ToolResult:
        return ToolResult(
            name="query_policy",
            observation="已查询到演示保单，状态为待承保。",
            data={"policy_no": "DEMO-POLICY-20260706", "status": "pending_underwriting"},
        )
