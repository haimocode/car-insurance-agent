from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import hashlib
from typing import Any, Callable, FrozenSet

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


@dataclass(frozen=True)
class ToolContext:
    """Trusted request metadata. It is deliberately separate from LLM slots/arguments."""
    subject_id: str
    tenant_id: str = "default"
    scopes: FrozenSet[str] = frozenset()
    authn_level: str = "anonymous"
    request_id: str = ""


def authorize_tool_call(call: ToolCall, context: ToolContext | None) -> str:
    """Return a stable denial reason; query-policy authorization is fail-closed."""
    if call.name != "query_policy":
        return ""
    if context is None or not context.subject_id:
        return "missing_trusted_context"
    if "policy:read" not in context.scopes or context.authn_level not in {"authenticated", "strong"}:
        return "insufficient_authorization"
    supplied_subject = str(call.arguments.get("subject_id") or call.arguments.get("user_id") or "")
    if supplied_subject and supplied_subject != context.subject_id:
        return "cross_subject_request"
    supplied_tenant = str(call.arguments.get("tenant_id") or "")
    if supplied_tenant and supplied_tenant != context.tenant_id:
        return "cross_tenant_request"
    return ""


ToolHandler = Callable[[dict[str, Any]], ToolResult]


WBMK_COMPANY_ID = "WBMK1000000"


def _redacted_carrier_quote_response(slots: dict[str, Any]) -> dict[str, Any]:
    quote_request = slots.get("quote_request") if isinstance(slots.get("quote_request"), dict) else {}
    request_data = quote_request.get("requestData", {}) if isinstance(quote_request, dict) else {}
    car_info = request_data.get("carInfo", {}) if isinstance(request_data, dict) else {}
    requested_risks = request_data.get("riskList", []) if isinstance(request_data, dict) else []
    request_digest = str(quote_request.get("requestDigest") or slots.get("quote_request_digest") or "DEMO")
    quote_no = f"WBMK-DEMO-{request_digest[:16].upper()}"
    carrier_risks = _carrier_risks_from_request(requested_risks, quote_no)
    total_premium = sum(int(risk.get("sumPremium") or 0) for risk in carrier_risks)
    quote_expiry = (datetime.now() + timedelta(hours=2)).strftime("%Y%m%d%H%M%S")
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
                "totalPremium": total_premium,
                "comprehensiveScore": "80",
                "quoteExpiredTime": quote_expiry,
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
            "riskList": carrier_risks,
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


def _carrier_risks_from_request(requested_risks: list[dict[str, Any]], quote_no: str) -> list[dict[str, Any]]:
    if not requested_risks:
        requested_risks = [{"riskCode": "PCR04", "riskName": "交强险", "kindItemList": [{"kindCode": "PCR040101"}]}]
    premiums = {
        "PCR04": 950,
        "DEMO_CAR_DAMAGE": 620,
        "DEMO_THIRD_PARTY": 260,
        "DEMO_DRIVER_SEAT": 45,
        "DEMO_PASSENGER_SEAT": 80,
        "DEMO_EXTRA_MEDICAL": 55,
        "DEMO_ROAD_RESCUE": 0,
        "DEMO_HOLIDAY_DOUBLE": 25,
    }
    response: list[dict[str, Any]] = []
    for risk in requested_risks:
        risk_code = risk.get("riskCode", "")
        premium = premiums.get(risk_code, 50)
        if risk_code == "DEMO_THIRD_PARTY":
            kind_items = risk.get("kindItemList", [])
            amount = int(kind_items[0].get("sumAmount") or 3_000_000) if kind_items else 3_000_000
            premium = {2_000_000: 220, 3_000_000: 260, 5_000_000: 340}.get(amount, 260)
        kinds = []
        for kind in risk.get("kindItemList", []) or [{"kindCode": risk_code}]:
            kinds.append({
                "kindCode": kind.get("kindCode", risk_code),
                "sumAmount": kind.get("sumAmount", 122000 if risk_code == "PCR04" else None),
                "premium": premium,
                "kindItemScore": "80",
                "kindName": kind.get("kindName", risk.get("riskName", risk_code)),
                "premiumVatExclu": round(premium / 1.06, 2),
            })
        response.append({
            "riskCode": risk_code,
            "quoteNo": quote_no,
            "effectiveTime": "20260617000000",
            "expiredTime": "20270616235959",
            "sumPremium": premium,
            "clauseTypeCode": risk.get("clauseTypeCode", ""),
            "claimAdjustRatio": 0.7,
            "riskItemScore": "95",
            "kindItemList": kinds,
            "riskName": risk.get("riskName", risk_code),
            "sumPremiumVatExclu": round(premium / 1.06, 2),
        })
    return response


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
        self._order_links: dict[str, dict[str, Any]] = {}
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
                    "plan_version": "Confirmed quote plan version.",
                    "plan_digest": "Stable confirmed plan digest.",
                    "request_digest": "Stable quote request digest.",
                    "expiry": "Quote expiry time in yyyyMMddHHmmss.",
                    "final_quote_digest": "Stable final quote digest.",
                    "idempotency_key": "Stable idempotency key for this final quote.",
                },
            ),
        ]

    def call(self, call: ToolCall, slots: dict[str, str], context: ToolContext | None = None) -> ToolResult:
        with observe_node("tool_call", {"tool_name": call.name}):
            return self._call(call, slots, context)

    def _call(self, call: ToolCall, slots: dict[str, str], context: ToolContext | None = None) -> ToolResult:
        handler = self._handlers.get(call.name)
        if handler is None:
            return ToolResult(
                name=call.name,
                observation=f"Unknown tool: {call.name}.",
                data={"tool_error": "unknown_tool"},
                success=False,
            )
        denial = authorize_tool_call(call, context)
        if denial:
            # Do not disclose whether any requested policy exists.
            return ToolResult(call.name, "Policy access is not authorized.", {"tool_error": "authorization_denied", "reason_code": denial}, False)

        if call.name == "create_order_link":
            merged = {key: value for key, value in call.arguments.items() if value}
        else:
            merged = dict(slots)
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
        quote_request = slots.get("quote_request") if isinstance(slots.get("quote_request"), dict) else {}
        request_digest = quote_request.get("requestDigest") or slots.get("quote_request_digest", "")
        if request_digest and slots.get("quote_submitted_digest") == request_digest and slots.get("quote_id"):
            return ToolResult(
                name="quote_idempotent",
                observation=f"Duplicate quote confirmation ignored; existing quote_id={slots.get('quote_id')}.",
                data={
                    "quote_id": slots.get("quote_id", ""),
                    "quote_no": slots.get("quote_no", slots.get("quote_id", "")),
                    "quote_status": slots.get("quote_status", "success"),
                    "quote_total_premium": slots.get("quote_total_premium", ""),
                    "quote_precheck_status": "passed",
                    "next_action": "guide_to_order",
                    "quote_submitted_digest": request_digest,
                },
            )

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
        required = [
            "quote_id",
            "carrier",
            "plan_version",
            "plan_digest",
            "request_digest",
            "expiry",
            "final_quote_digest",
            "idempotency_key",
        ]
        missing = [field for field in required if not slots.get(field)]
        if missing:
            return ToolResult(
                name="create_order_link_invalid",
                observation=f"Cannot create order link; missing fields: {', '.join(missing)}.",
                data={"order_link_status": "invalid_request", "missing_fields": ",".join(missing)},
                success=False,
            )
        if any(key in slots for key in ("plate_no", "vin", "owner_name", "id_no", "credentialNo", "licenceNo")):
            return ToolResult(
                name="create_order_link_invalid",
                observation="Cannot create order link; request contains PII fields.",
                data={"order_link_status": "invalid_request", "tool_error": "pii_not_allowed"},
                success=False,
            )
        try:
            if datetime.strptime(str(slots["expiry"]), "%Y%m%d%H%M%S") <= datetime.now():
                return ToolResult(
                    name="create_order_link_invalid",
                    observation="Cannot create order link; quote is expired.",
                    data={"order_link_status": "expired", "tool_error": "quote_expired"},
                    success=False,
                )
        except ValueError:
            return ToolResult(
                name="create_order_link_invalid",
                observation="Cannot create order link; invalid expiry time.",
                data={"order_link_status": "invalid_request", "tool_error": "invalid_expiry"},
                success=False,
            )
        digest_payload = {
            key: slots[key]
            for key in ("quote_id", "carrier", "plan_version", "plan_digest", "request_digest", "expiry")
        }
        expected_digest = hashlib.sha256(
            json.dumps(digest_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()[:32]
        if slots["final_quote_digest"] != expected_digest or slots["idempotency_key"] != f"order-link:{expected_digest}":
            return ToolResult(
                name="create_order_link_invalid",
                observation="Cannot create order link; final quote digest does not match the request.",
                data={"order_link_status": "invalid_request", "tool_error": "digest_mismatch"},
                success=False,
            )
        idempotency_key = str(slots["idempotency_key"])
        existing = self._order_links.get(idempotency_key)
        if existing:
            return ToolResult(
                name="create_order_link_idempotent",
                observation="Existing demo order link returned for the same final quote.",
                data=dict(existing),
            )
        token_payload = {
            "carrier": slots["carrier"],
            "plan_version": slots["plan_version"],
            "plan_digest": slots["plan_digest"],
            "request_digest": slots["request_digest"],
            "final_quote_digest": slots["final_quote_digest"],
            "idempotency_key": idempotency_key,
        }
        token = hashlib.sha256(json.dumps(token_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()[:24]
        data = {
            "order_link": f"https://example.com/auto-insurance/order/t/{token}",
            "order_link_status": "ready",
            "order_link_token": token,
            "order_link_final_digest": slots["final_quote_digest"],
        }
        self._order_links[idempotency_key] = data
        return ToolResult(
            name="create_order_link",
            observation=f"Created demo order link for carrier={slots['carrier']}, plan_version={slots['plan_version']}.",
            data=dict(data),
        )


class InsuranceTools(BusinessToolRegistry):
    """Backward-compatible alias used by the current agent."""
