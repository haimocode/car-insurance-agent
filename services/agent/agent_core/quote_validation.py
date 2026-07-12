"""Deterministic quote precheck used immediately before carrier execution."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any


ALLOWED_RISKS = {
    "PCR04",
    "DEMO_CAR_DAMAGE",
    "DEMO_THIRD_PARTY",
    "DEMO_DRIVER_SEAT",
    "DEMO_PASSENGER_SEAT",
    "DEMO_EXTRA_MEDICAL",
    "DEMO_HOLIDAY_DOUBLE",
    "DEMO_ROAD_RESCUE",
}
THIRD_PARTY_AMOUNTS = {2_000_000, 3_000_000, 5_000_000}
SENSITIVE_FIELDS = {"id_no", "credentialNo", "owner_name", "name"}


@dataclass(frozen=True)
class QuotePrecheckResult:
    status: str
    blocking: bool
    reason_code: str = ""
    failed_fields: list[str] = field(default_factory=list)
    confirm_fields: list[str] = field(default_factory=list)
    next_action: str = "continue_quote"
    user_message: str = ""

    def to_data(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["quote_precheck_status"] = payload.pop("status")
        payload["quote_precheck_reason"] = payload.pop("reason_code")
        return payload


def validate_quote_request(slots: dict[str, Any]) -> QuotePrecheckResult:
    request = slots.get("quote_request")
    request_data = request.get("requestData", {}) if isinstance(request, dict) else {}
    car_info = request_data.get("carInfo", {}) if isinstance(request_data, dict) else {}
    stakeholders = request_data.get("stakeholderList", []) if isinstance(request_data, dict) else []
    risk_list = request_data.get("riskList", []) if isinstance(request_data, dict) else []

    missing: list[str] = []
    for field_name in ("areaCode", "licenceNo", "vin"):
        if not car_info.get(field_name):
            missing.append(f"carInfo.{field_name}")
    if not risk_list:
        missing.append("riskList")
    if not stakeholders:
        missing.append("stakeholderList")
    else:
        first = stakeholders[0]
        if not first.get("name"):
            missing.append("stakeholderList.name")
        if not first.get("credentialNo"):
            missing.append("stakeholderList.credentialNo")
    if missing:
        return QuotePrecheckResult(
            status="need_user_input",
            blocking=True,
            reason_code="QUOTE_REQUIRED_FIELDS_MISSING",
            failed_fields=missing,
            next_action="ask_user",
            user_message="报价资料还不完整，请补充缺失字段后再继续。",
        )

    invalid_risks = [risk.get("riskCode") for risk in risk_list if risk.get("riskCode") not in ALLOWED_RISKS]
    if invalid_risks:
        return QuotePrecheckResult(
            status="manual_fallback",
            blocking=True,
            reason_code="QUOTE_UNSUPPORTED_RISK",
            failed_fields=["riskList.riskCode"],
            next_action="transfer_manual",
            user_message="当前方案包含未配置的险种，需要人工确认后报价。",
        )

    for risk in risk_list:
        for kind in risk.get("kindItemList", []):
            amount = kind.get("sumAmount")
            if risk.get("riskCode") == "PCR04" and amount not in (None, 122_000):
                return QuotePrecheckResult(
                    status="need_user_confirm",
                    blocking=True,
                    reason_code="COMPULSORY_AMOUNT_NOT_EDITABLE",
                    failed_fields=["riskList.kindItemList.sumAmount"],
                    next_action="ask_user",
                    user_message="交强险责任限额不能作为自定义保额写入，请确认是否要调整商业三者险。",
                )
            if risk.get("riskCode") == "DEMO_THIRD_PARTY" and amount not in THIRD_PARTY_AMOUNTS:
                return QuotePrecheckResult(
                    status="auto_repairable",
                    blocking=True,
                    reason_code="QUOTE_AMOUNT_INVALID",
                    failed_fields=["riskList.kindItemList.sumAmount"],
                    confirm_fields=["third_party_amount"],
                    next_action="repair_plan",
                    user_message="三者险保额档位不支持，可以调整为 200 万、300 万或 500 万，请确认。",
                )

    if "vehicleTaxation" in request_data or slots.get("user_vehicle_tax"):
        return QuotePrecheckResult(
            status="need_user_confirm",
            blocking=True,
            reason_code="VEHICLE_TAX_NOT_USER_EDITABLE",
            failed_fields=["vehicleTaxation"],
            next_action="remove_user_tax",
            user_message="车船税以保司或税务规则返回为准，不能用手工金额覆盖。",
        )

    credential = str(stakeholders[0].get("credentialNo", "")).upper()
    if not re.fullmatch(r"\d{17}[0-9X]", credential):
        return QuotePrecheckResult(
            status="need_user_input",
            blocking=True,
            reason_code="QUOTE_CREDENTIAL_INVALID",
            failed_fields=["stakeholderList.credentialNo"],
            next_action="ask_user",
            user_message="证件号码格式无法用于报价，请核对后重新提供。",
        )

    confirm_fields: list[str] = []
    if slots.get("sensitive_fields_confirmed") != "true":
        confirm_fields.extend(["owner_name", "id_no"])
    ocr_fields = slots.get("ocr_fields") if isinstance(slots.get("ocr_fields"), dict) else {}
    for name, item in ocr_fields.items():
        confidence = float(item.get("confidence", 0)) if isinstance(item, dict) else 0
        confirmed = bool(item.get("confirmed")) if isinstance(item, dict) else False
        threshold = 0.95 if name in SENSITIVE_FIELDS else 0.90
        if not confirmed and (confidence < threshold or name in SENSITIVE_FIELDS):
            confirm_fields.append(name)
    if confirm_fields:
        return QuotePrecheckResult(
            status="need_user_confirm",
            blocking=True,
            reason_code="QUOTE_FIELDS_REQUIRE_CONFIRMATION",
            confirm_fields=sorted(set(confirm_fields)),
            next_action="ask_user",
            user_message="OCR 低置信字段和敏感证件信息需要你确认无误后才能报价。",
        )

    return QuotePrecheckResult(status="passed", blocking=False)

