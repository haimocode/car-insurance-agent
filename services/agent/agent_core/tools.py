from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable


@dataclass(frozen=True)
class ToolResult:
    name: str
    observation: str
    data: dict[str, str]
    success: bool = True


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    parameters: dict[str, str]


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: dict[str, str] = field(default_factory=dict)


ToolHandler = Callable[[dict[str, str]], ToolResult]


class BusinessToolRegistry:
    """Local function-calling registry for the five insurance business tools."""

    def __init__(self) -> None:
        self._handlers: dict[str, ToolHandler] = {
            "bind_vehicle": self._bind_vehicle,
            "quote": self._quote,
            "query_policy": self._query_policy,
            "ocr": self._ocr,
            "create_order_link": self._create_order_link,
        }

    def definitions(self) -> list[ToolDefinition]:
        return [
            ToolDefinition(
                name="bind_vehicle",
                description="Bind vehicle information to the current insurance session.",
                parameters={
                    "plate_no": "Vehicle plate number.",
                    "vin": "Vehicle identification number.",
                    "owner_name": "Optional owner name.",
                },
            ),
            ToolDefinition(
                name="quote",
                description="Create carrier quote candidates from vehicle/profile slots and retrieved rules.",
                parameters={
                    "plate_no": "Vehicle plate number.",
                    "vin": "Vehicle identification number.",
                    "owner_name": "Owner name.",
                    "id_no": "Owner identity number.",
                    "coverage_plan": "Coverage plan code.",
                },
            ),
            ToolDefinition(
                name="query_policy",
                description="Query policy status by plate/id/order/policy identifiers.",
                parameters={
                    "plate_no": "Vehicle plate number.",
                    "id_no": "Owner identity number.",
                    "policy_no": "Optional policy number.",
                    "order_id": "Optional order id.",
                },
            ),
            ToolDefinition(
                name="ocr",
                description="Recognize vehicle document images and extract plate, VIN, owner, and id fields.",
                parameters={
                    "image_path": "Local image path or uploaded object key.",
                    "document_type": "driving_license, id_card, or unknown.",
                },
            ),
            ToolDefinition(
                name="create_order_link",
                description="Create a demo insurance order/payment link after quote confirmation.",
                parameters={
                    "carrier": "Carrier code.",
                    "quote_id": "Selected quote id.",
                    "plate_no": "Vehicle plate number.",
                },
            ),
        ]

    def call(self, call: ToolCall, slots: dict[str, str]) -> ToolResult:
        handler = self._handlers.get(call.name)
        if handler is None:
            return ToolResult(
                name=call.name,
                observation=f"Unknown tool: {call.name}.",
                data={"tool_error": "unknown_tool"},
                success=False,
            )

        merged = dict(slots)
        merged.update({key: value for key, value in call.arguments.items() if value})
        return handler(merged)

    def _bind_vehicle(self, slots: dict[str, str]) -> ToolResult:
        missing = [field for field in ["plate_no", "vin"] if not slots.get(field)]
        if missing:
            return ToolResult(
                name="bind_vehicle",
                observation=f"Cannot bind vehicle; missing fields: {', '.join(missing)}.",
                data={"missing_fields": ",".join(missing)},
                success=False,
            )

        return ToolResult(
            name="bind_vehicle",
            observation=f"Vehicle {slots.get('plate_no')} is bound to the current session.",
            data={
                "vehicle_bound": "true",
                "plate_no": slots.get("plate_no", ""),
                "vin": slots.get("vin", ""),
            },
        )

    def _quote(self, slots: dict[str, str]) -> ToolResult:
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
                "quote_id": "QUOTE-DEMO-20260707",
                "quotes": "pingan:4380;picc:4520;cpic:4690",
                "quote_status": "success",
                "retrieval": "milvus_hnsw_top_k_8",
            },
        )

    def _query_policy(self, slots: dict[str, str]) -> ToolResult:
        return ToolResult(
            name="query_policy",
            observation="Found demo policy with pending underwriting status.",
            data={
                "policy_no": slots.get("policy_no", "DEMO-POLICY-20260707"),
                "policy_status": "pending_underwriting",
            },
        )

    def _ocr(self, slots: dict[str, str]) -> ToolResult:
        image_path = slots.get("image_path", "demo-driving-license.jpg")
        return ToolResult(
            name="ocr",
            observation=f"OCR extracted demo fields from {image_path}.",
            data={
                "image_path": image_path,
                "document_type": slots.get("document_type", "driving_license"),
                "plate_no": slots.get("plate_no", "沪A12345"),
                "vin": slots.get("vin", "LSVNV2182E1234567"),
                "owner_name": slots.get("owner_name", "Demo Owner"),
            },
        )

    def _create_order_link(self, slots: dict[str, str]) -> ToolResult:
        carrier = slots.get("carrier", "pingan")
        quote_id = slots.get("quote_id", "QUOTE-DEMO-20260707")
        return ToolResult(
            name="create_order_link",
            observation=f"Created demo order link for carrier={carrier}, quote_id={quote_id}.",
            data={
                "order_link": f"https://example.com/auto-insurance/order/{quote_id}",
                "order_link_status": "created",
            },
        )


class InsuranceTools(BusinessToolRegistry):
    """Backward-compatible alias used by the current agent."""

