from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable

from .quote_validation import validate_quote_request
from .observability import add_event, observe_node


@dataclass(frozen=True)
class ToolResult:
    name: str
    observation: str
    data: dict[str, Any]
    success: bool = True


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    parameters: dict[str, str]


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


ToolHandler = Callable[[dict[str, Any]], ToolResult]


WBMK_COMPANY_ID = "WBMK1000000"


def _redacted_carrier_quote_response(slots: dict[str, Any]) -> dict[str, Any]:
    quote_request = slots.get("quote_request") if isinstance(slots.get("quote_request"), dict) else {}
    request_data = quote_request.get("requestData", {}) if isinstance(quote_request, dict) else {}
    car_info = request_data.get("carInfo", {}) if isinstance(request_data, dict) else {}
    quote_no = "WBMK-DEMO-QUOTE-20260616235247"
    return {
        "requestType": "wesure.car.quote",
        "requestId": quote_request.get("requestId", slots.get("request_id", "demo-request-20260616235247"))
        if isinstance(quote_request, dict)
        else slots.get("request_id", "demo-request-20260616235247"),
        "responseTime": "20260616235247",
        "companyId": quote_request.get("companyId", slots.get("companyId", slots.get("carrier", WBMK_COMPANY_ID)))
        if isinstance(quote_request, dict)
        else slots.get("companyId", slots.get("carrier", WBMK_COMPANY_ID)),
        "resultCode": "000000",
        "resultMsg": "成功",
        "responseData": {
            "basicInfo": {
                "totalPremium": 1310,
                "comprehensiveScore": "80",
                "quoteExpiredTime": "20260616235959",
            },
            "carInfo": {
                "licenceNo": "<plate_no>",
                "vin": "<vin>",
                "engineNo": "<engine_no>",
                "modelName": car_info.get("modelName", slots.get("modelName", "北京现代BH7200AY")),
                "modelDifferFlag": "0",
                "firstRegisterDate": car_info.get("firstRegisterDate", slots.get("firstRegisterDate", "20200831")),
                "licenceType": "02",
            },
            "riskList": [
                {
                    "riskCode": "PCR04",
                    "quoteNo": quote_no,
                    "effectiveTime": "20260617000000",
                    "expiredTime": "20270616235959",
                    "sumPremium": 950,
                    "clauseTypeCode": "PCR0401",
                    "claimAdjustRatio": 0.7,
                    "riskItemScore": "95",
                    "kindItemList": [
                        {
                            "kindCode": "PCR040101",
                            "sumAmount": 122000,
                            "premium": 950,
                            "kindItemScore": "80",
                            "kindName": "机动车交通事故责任强制保险",
                            "premiumVatExclu": 896.23,
                        }
                    ],
                    "riskName": "交强险",
                    "sumPremiumVatExclu": 896.23,
                }
            ],
            "extSaleList": [
                {
                    "productCode": slots.get("productCode", "PA2F"),
                    "comboCode": slots.get("comboCode", "PA3F06"),
                    "enabledStatus": 1,
                    "disabledMsg": "tying plan_code is empty",
                }
            ],
            "vehicleTaxation": {
                "taxationTypeCode": "T",
                "annualTaxAmount": 360,
                "sumTaxAmount": 360,
                "taxStartDate": "20260101",
                "taxEndDate": "20261231",
            },
            "extInfo": {},
        },
    }


def _summarize_risks(carrier_response: dict[str, Any]) -> str:
    risks = carrier_response["responseData"].get("riskList", [])
    parts: list[str] = []
    for risk in risks:
        kinds = risk.get("kindItemList", [])
        amount_parts = [
            f"{kind.get('kindName', kind.get('kindCode'))}:{kind.get('sumAmount')}元/{kind.get('premium')}元"
            for kind in kinds
        ]
        parts.append(f"{risk.get('riskName')} 保费{risk.get('sumPremium')}元 ({';'.join(amount_parts)})")
    return "；".join(parts)


def _summarize_tax(carrier_response: dict[str, Any]) -> str:
    tax = carrier_response["responseData"].get("vehicleTaxation", {})
    if not tax:
        return ""
    return (
        f"车船税{tax.get('sumTaxAmount')}元，税期"
        f"{tax.get('taxStartDate')}-{tax.get('taxEndDate')}"
    )


def _ext_sale_status(carrier_response: dict[str, Any]) -> str:
    ext_sales = carrier_response["responseData"].get("extSaleList", [])
    if not ext_sales:
        return "not_requested"
    if any(item.get("disabledMsg") for item in ext_sales):
        return "unavailable"
    return "available"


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
                    "companyId": "Carrier company code, defaults to WBMK1000000 for the demo.",
                    "flowId": "Quote flow id.",
                    "carInfo": "Vehicle fields, including plate, VIN, model and registration date.",
                    "stakeholderList": "Owner/applicant/insured stakeholder fields.",
                    "riskList": "Requested risks built from quote rules.",
                    "extSaleList": "Optional ext sale product selections.",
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
        with observe_node("tool_call", {"tool_name": call.name}):
            return self._call(call, slots)

    def _call(self, call: ToolCall, slots: dict[str, str]) -> ToolResult:
        handler = self._handlers.get(call.name)
        if handler is None:
            return ToolResult(
                name=call.name,
                observation=f"Unknown tool: {call.name}.",
                data={"tool_error": "unknown_tool"},
                success=False,
            )

        merged: dict[str, Any] = dict(slots)
        merged.update({key: value for key, value in call.arguments.items() if value})
        return handler(merged)

    def _bind_vehicle(self, slots: dict[str, Any]) -> ToolResult:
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

    def _quote(self, slots: dict[str, Any]) -> ToolResult:
        with observe_node("quote_response", {"carrier": "configured"}):
            return self._execute_quote(slots)

    def _execute_quote(self, slots: dict[str, Any]) -> ToolResult:
        precheck = validate_quote_request(slots)
        if precheck.blocking:
            return ToolResult(
                name="quote_precheck",
                observation=precheck.user_message,
                data=precheck.to_data(),
                success=False,
            )

        if slots.get("simulate_quote_failure") == "true":
            retry_count = int(slots.get("quote_retry_count", 0))
            if slots.get("simulate_failure_code") == "QUOTE_SYSTEM_RETRYABLE" and retry_count < 1:
                return ToolResult(
                    name="quote_retry",
                    observation="Carrier is temporarily unavailable; retry the quote once.",
                    data={
                        "quote_status": "quote_retryable_failed",
                        "last_failure_reason": "QUOTE_SYSTEM_RETRYABLE",
                        "quote_retry_count": str(retry_count + 1),
                        "next_action": "retry_quote",
                    },
                    success=False,
                )
            if slots.get("simulate_failure_code") in {"QUOTE_SYSTEM_FATAL", "QUOTE_CARRIER_REJECTED"} or retry_count >= 1:
                add_event("quote.handoff", {"reason_category": "unrecoverable"})
                return ToolResult(
                    name="quote_manual_fallback",
                    observation="The quote cannot be recovered automatically; transfer to a human specialist.",
                    data={
                        "quote_status": "quote_failed_final",
                        "last_failure_reason": slots.get("simulate_failure_code", "QUOTE_RETRY_EXHAUSTED"),
                        "manual_fallback_reason": slots.get("simulate_failure_code", "QUOTE_RETRY_EXHAUSTED"),
                        "next_action": "transfer_manual",
                    },
                    success=False,
                )
            return ToolResult(
                name="quote",
                observation="Quote failed: carrier returned field validation error.",
                data={
                    "quote_status": "quote_need_user_input",
                    "last_failure_reason": "QUOTE_MISSING_MODEL",
                    "failed_fields": "modelCode,modelName",
                    "next_action": "bind_vehicle_or_confirm_model",
                },
                success=False,
            )

        carrier_response = _redacted_carrier_quote_response(slots)
        basic_info = carrier_response["responseData"]["basicInfo"]
        risk = carrier_response["responseData"]["riskList"][0]
        ext_sale_status = _ext_sale_status(carrier_response)
        quote_no = risk["quoteNo"]
        quote_status = "success"
        observation = (
            f"Carrier quote succeeded for {carrier_response['companyId']}; "
            f"totalPremium={basic_info['totalPremium']}, quoteNo={quote_no}, "
            f"extSaleStatus={ext_sale_status}."
        )
        return ToolResult(
            name="quote",
            observation=observation,
            data={
                "quote_id": quote_no,
                "quote_no": quote_no,
                "carrier": carrier_response["companyId"],
                "quote_status": quote_status,
                "quote_total_premium": str(basic_info["totalPremium"]),
                "quote_expired_time": basic_info["quoteExpiredTime"],
                "risk_summary": _summarize_risks(carrier_response),
                "tax_summary": _summarize_tax(carrier_response),
                "ext_sale_status": ext_sale_status,
                "underwriting_status": "not_started",
                "order_link_status": "not_created",
                "quote_precheck_status": "passed",
                "next_action": "guide_to_order",
                "carrier_response": json.dumps(carrier_response, ensure_ascii=False, separators=(",", ":")),
                "retrieval": "milvus_top_k_20+bge_reranker_top_5",
                "retrieved_rules": json.dumps(slots.get("retrieved_rules", []), ensure_ascii=False, separators=(",", ":")),
            },
        )

    def _query_policy(self, slots: dict[str, Any]) -> ToolResult:
        return ToolResult(
            name="query_policy",
            observation="Found demo policy with pending underwriting status.",
            data={
                "policy_no": slots.get("policy_no", "DEMO-POLICY-20260707"),
                "policy_status": "pending_underwriting",
            },
        )

    def _ocr(self, slots: dict[str, Any]) -> ToolResult:
        with observe_node("ocr_validation", {"document_type": str(slots.get("document_type", "driving_license"))}):
            image_path = slots.get("image_path", "demo-driving-license.jpg")
            return ToolResult(
            name="ocr",
            observation=f"OCR extracted candidate fields from {image_path}; confirmation is required.",
            data={
                "image_path": image_path,
                "document_type": slots.get("document_type", "driving_license"),
                "ocr_fields": {
                    "plate_no": {"value": slots.get("plate_no", "<plate_no>"), "confidence": 0.94, "confirmed": False},
                    "vin": {"value": slots.get("vin", "<vin>"), "confidence": 0.86, "confirmed": False},
                    "owner_name": {"value": slots.get("owner_name", "<name>"), "confidence": 0.92, "confirmed": False},
                    "id_no": {"value": "<id_no>", "confidence": 0.88, "confirmed": False},
                },
                "ocr_confirm_pending": "plate_no,vin,owner_name,id_no",
                "next_action": "confirm_ocr_fields",
            },
            )

    def _create_order_link(self, slots: dict[str, Any]) -> ToolResult:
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
