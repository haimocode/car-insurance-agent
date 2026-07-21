from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from .quote_plan import (
    apply_plan_patch,
    canonical_request_digest,
    ensure_canonical_plan,
    format_quote_success,
    lowering_warning,
    parse_plan_turn,
    pending_patch_payload,
    plan_digest_fields,
    readable_patch_confirmation,
    risk_list_for_plan,
    submit_summary,
)
from .slot_filling import CANONICAL_PLANS, DEFAULT_RECOMMENDED_PLAN, SlotFillResult


class QuoteStage(StrEnum):
    ENTRY_CONFIRMATION = "entry_confirmation"
    COLLECTING_VEHICLE = "collecting_vehicle"
    COLLECTING_QUOTE_DATA = "collecting_quote_data"
    DERIVING_PLAN = "deriving_plan"
    AWAITING_SENSITIVE_CONFIRMATION = "awaiting_sensitive_confirmation"
    PRECHECKING = "prechecking"
    AWAITING_SUBMIT_CONFIRMATION = "awaiting_submit_confirmation"
    SUBMITTING = "submitting"
    QUOTED = "quoted"
    AWAITING_FINAL_PLAN_CONFIRMATION = "awaiting_final_plan_confirmation"
    CREATING_ORDER_LINK = "creating_order_link"
    ORDER_LINK_READY = "order_link_ready"
    ADJUSTING = "adjusting"
    AWAITING_PATCH_CONFIRMATION = "awaiting_patch_confirmation"
    RETRYING = "retrying"
    REPAIRING = "repairing"
    MANUAL_HANDOFF = "manual_handoff"


class ConfirmationKind(StrEnum):
    QUOTE_ENTRY = "quote_entry"
    SENSITIVE_FIELDS = "sensitive_fields"
    QUOTE_SUBMIT = "quote_submit"
    PLAN_PATCH = "plan_patch"
    ORDER_LINK_FINAL_PLAN = "order_link_final_plan"


VEHICLE_FIELDS = ["plate_no", "vin"]
QUOTE_DATA_FIELDS = ["owner_name", "id_no", "areaCode"]
SENSITIVE_DIGEST_FIELDS = ["owner_name", "id_no", "plate_no", "vin", "areaCode"]
SUBMIT_DIGEST_FIELDS = ["plate_no", "vin", "owner_name", "id_no", "areaCode", "canonical_plan"]
FIELD_LABELS = {
    "plate_no": "车牌号",
    "vin": "车架号/VIN",
    "owner_name": "车主姓名",
    "id_no": "证件号",
    "areaCode": "投保城市",
}


@dataclass(frozen=True)
class QuoteDecision:
    action: str
    message: str = ""
    updates: dict[str, Any] = field(default_factory=dict)
    clear_pending_confirmation: bool = False
    confirmation: dict[str, str] = field(default_factory=dict)
    tool_name: str = ""
    required_fields: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def handled(self) -> bool:
        return self.action != "pass"


def reduce_quote_turn(
    *,
    active_process: str,
    quote_stage: str,
    pending_confirmation: dict[str, str],
    pending_action: str,
    slots: dict[str, Any],
    slot_result: SlotFillResult,
    intent_name: str,
) -> QuoteDecision:
    if slot_result.errors:
        return QuoteDecision(
            action="ask_follow_up",
            message="；".join(slot_result.errors),
        )

    if _is_active(active_process, quote_stage) and slot_result.control == "cancel":
        if pending_confirmation.get("kind") == ConfirmationKind.ORDER_LINK_FINAL_PLAN.value:
            return QuoteDecision(
                action="quoted",
                message="已取消创建投保链接，当前报价仍会保留。",
                updates={"quote_stage": QuoteStage.QUOTED.value, "pending_order_link_digest": ""},
                clear_pending_confirmation=True,
            )
        return QuoteDecision(
            action="cancelled",
            message="已取消本次报价流程。你可以继续咨询方案建议，或重新发起正式报价。",
            updates={"active_process": "", "quote_stage": "", "pending_action": ""},
            clear_pending_confirmation=True,
        )

    if pending_action == "formal_quote" and slot_result.control in {"deny", "cancel"}:
        return QuoteDecision(
            action="cancelled",
            message="已取消进入正式报价流程。",
            updates={"active_process": "", "quote_stage": "", "pending_action": ""},
            clear_pending_confirmation=True,
        )
    if _is_pending_entry_from_advice(pending_action, slot_result.control):
        return _after_entry_confirmed(slots, from_advice=True)

    if _has_confirmation(pending_confirmation):
        return _consume_confirmation(
            quote_stage=quote_stage,
            pending_confirmation=pending_confirmation,
            slots=slots,
            slot_result=slot_result,
        )

    if not _is_active(active_process, quote_stage):
        if intent_name == "quote":
            digest = digest_for(slots, ["need_profile", "recommended_plan_code"])
            return QuoteDecision(
                action="ask_confirmation",
                message="正式报价会进入资料收集和报价前校验流程。请回复“确认”后继续。",
                updates={
                    "active_process": "quote",
                    "quote_stage": QuoteStage.ENTRY_CONFIRMATION.value,
                    "pending_action": "formal_quote",
                },
                confirmation={
                    "kind": ConfirmationKind.QUOTE_ENTRY.value,
                    "digest": digest,
                    "fields": "need_profile,recommended_plan_code",
                },
            )
        if intent_name == "send_order_link":
            return QuoteDecision(
                action="quoted",
                message="还没有可用于创建投保链接的成功报价，请先完成正式报价。",
            )
        return QuoteDecision(action="pass")

    if quote_stage in {"", QuoteStage.ENTRY_CONFIRMATION.value}:
        return QuoteDecision(
            action="ask_confirmation",
            message="请先确认是否进入正式报价流程。",
            confirmation={
                "kind": ConfirmationKind.QUOTE_ENTRY.value,
                "digest": digest_for(slots, ["need_profile", "recommended_plan_code"]),
                "fields": "need_profile,recommended_plan_code",
            },
        )

    if quote_stage == QuoteStage.QUOTED.value:
        return _handle_quoted_turn(slots, slot_result, intent_name=intent_name)

    if quote_stage == QuoteStage.AWAITING_FINAL_PLAN_CONFIRMATION.value:
        return _ask_final_plan_confirmation(slots)

    if quote_stage == QuoteStage.CREATING_ORDER_LINK.value:
        return _create_order_link_decision(slots)

    if quote_stage == QuoteStage.ORDER_LINK_READY.value:
        return _handle_order_link_ready(slots, slot_result, intent_name=intent_name)

    if quote_stage == QuoteStage.MANUAL_HANDOFF.value:
        return QuoteDecision(
            action="manual_handoff",
            message="当前报价已转人工处理。你可以补充资料，我会记录在当前会话里。",
        )

    if quote_stage in {QuoteStage.COLLECTING_VEHICLE.value, QuoteStage.COLLECTING_QUOTE_DATA.value, QuoteStage.DERIVING_PLAN.value}:
        return _next_collection_step(slots, source_text=slot_result.raw_text)

    if quote_stage == QuoteStage.AWAITING_PATCH_CONFIRMATION.value:
        return _consume_pending_patch(slots, slot_result)

    if quote_stage == QuoteStage.AWAITING_SENSITIVE_CONFIRMATION.value:
        return _ask_sensitive_confirmation(slots)

    if quote_stage == QuoteStage.PRECHECKING.value:
        return QuoteDecision(action="run_precheck", updates={"quote_stage": QuoteStage.PRECHECKING.value})

    if quote_stage == QuoteStage.AWAITING_SUBMIT_CONFIRMATION.value:
        return _ask_submit_confirmation(slots)

    if quote_stage == QuoteStage.SUBMITTING.value:
        return QuoteDecision(action="submit_quote", tool_name="quote")

    return QuoteDecision(action="pass")


def decide_after_tool_result(tool_name: str, tool_result: Any, slots: dict[str, Any]) -> QuoteDecision:
    data = getattr(tool_result, "data", {}) or {}
    result_name = getattr(tool_result, "name", tool_name)
    success = bool(getattr(tool_result, "success", False))

    if tool_name == "bind_vehicle":
        if success:
            return _next_collection_step(slots | data)
        return QuoteDecision(
            action="ask_follow_up",
            message="绑定车辆还缺少车牌号或 VIN，请补充后继续。",
            updates={"quote_stage": QuoteStage.COLLECTING_VEHICLE.value},
        )

    if tool_name == "quote":
        if success:
            requote = bool(slots.get("current_quote_snapshot")) and str(slots.get("current_quote_version", "")) != "1"
            return QuoteDecision(
                action="quoted",
                message=format_quote_success(slots | data, requote=requote),
                updates={
                    "quote_stage": QuoteStage.QUOTED.value,
                    "active_process": "quote",
                    "pending_action": "",
                    "quote_submitted_digest": slots.get("quote_request_digest", ""),
                    "quote_submit_confirmed": "true",
                },
                clear_pending_confirmation=True,
            )
        next_action = data.get("next_action", "")
        if result_name == "quote_retry" or next_action == "retry_quote":
            return QuoteDecision(
                action="retry_quote",
                message="报价接口临时不可用，自动重试一次。",
                updates={"quote_stage": QuoteStage.RETRYING.value},
                tool_name="quote",
            )
        if next_action == "transfer_manual" or result_name == "quote_manual_fallback":
            return QuoteDecision(
                action="manual_handoff",
                message="自动报价无法继续，已转人工处理。",
                updates={"quote_stage": QuoteStage.MANUAL_HANDOFF.value, "active_process": "quote"},
                clear_pending_confirmation=True,
            )
        return QuoteDecision(
            action="repairing",
            message=getattr(tool_result, "observation", "") or "报价未通过，需要修正资料后继续。",
            updates={"quote_stage": QuoteStage.REPAIRING.value},
        )

    if tool_name == "create_order_link":
        if success:
            return QuoteDecision(
                action="order_link_ready",
                message=f"投保链接已生成：{data.get('order_link', '')}",
                updates={
                    "quote_stage": QuoteStage.ORDER_LINK_READY.value,
                    "active_process": "quote",
                    "pending_action": "",
                    "order_link_status": "ready",
                    "order_link_final_digest": slots.get("pending_order_link_digest", ""),
                    "order_link_retry_count": "",
                    "pending_order_link_digest": "",
                },
                clear_pending_confirmation=True,
            )
        retryable = result_name == "create_order_link_retryable" or data.get("next_action") == "retry_order_link"
        retry_count = int(slots.get("order_link_retry_count") or 0)
        if retryable and retry_count < 1:
            precheck = _order_link_precheck(slots)
            return QuoteDecision(
                action="retry_order_link",
                message="创建投保链接接口临时不可用，自动重试一次。",
                updates={
                    "quote_stage": QuoteStage.CREATING_ORDER_LINK.value,
                    "order_link_retry_count": str(retry_count + 1),
                },
                tool_name="create_order_link",
                metadata={"order_link_args": precheck["arguments"]} if precheck.get("ok") else {},
            )
        return QuoteDecision(
            action="manual_handoff",
            message="投保链接暂时无法自动生成，已转人工处理；当前有效报价仍会保留。",
            updates={
                "quote_stage": QuoteStage.MANUAL_HANDOFF.value,
                "active_process": "quote",
                "order_link_status": "manual_handoff",
                "order_link_retry_count": "",
            },
            clear_pending_confirmation=True,
        )

    return QuoteDecision(action="pass")


def decide_after_precheck(precheck: Any, slots: dict[str, Any]) -> QuoteDecision:
    if not getattr(precheck, "blocking", False):
        return _ask_submit_confirmation(slots)

    status = getattr(precheck, "status", "")
    next_action = getattr(precheck, "next_action", "")
    message = getattr(precheck, "user_message", "") or "报价前校验未通过，请补充或确认后继续。"
    if status == "need_user_confirm":
        return _ask_sensitive_confirmation(slots, message=message)
    if status == "auto_repairable" or next_action == "repair_plan":
        return QuoteDecision(
            action="repairing",
            message=message,
            updates={"quote_stage": QuoteStage.REPAIRING.value},
        )
    if status == "manual_fallback" or next_action == "transfer_manual":
        return QuoteDecision(
            action="manual_handoff",
            message=message,
            updates={"quote_stage": QuoteStage.MANUAL_HANDOFF.value},
            clear_pending_confirmation=True,
        )
    return QuoteDecision(
        action="ask_follow_up",
        message=message,
        updates={"quote_stage": QuoteStage.COLLECTING_QUOTE_DATA.value},
        clear_pending_confirmation=True,
    )


def digest_for(slots: dict[str, Any], fields: list[str]) -> str:
    payload = {field: slots.get(field, "") for field in fields}
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def missing_vehicle_fields(slots: dict[str, Any]) -> list[str]:
    return [field for field in VEHICLE_FIELDS if not slots.get(field)]


def missing_quote_fields(slots: dict[str, Any]) -> list[str]:
    return [field for field in QUOTE_DATA_FIELDS if not slots.get(field)]


def canonical_plan(value: str) -> str:
    return value if value in CANONICAL_PLANS else DEFAULT_RECOMMENDED_PLAN


def _consume_confirmation(
    *,
    quote_stage: str,
    pending_confirmation: dict[str, str],
    slots: dict[str, Any],
    slot_result: SlotFillResult,
) -> QuoteDecision:
    kind = pending_confirmation.get("kind", "")
    if slot_result.control in {"deny", "cancel"}:
        if kind == ConfirmationKind.QUOTE_ENTRY.value:
            return QuoteDecision(
                action="cancelled",
                message="已取消进入正式报价流程。",
                updates={"active_process": "", "quote_stage": "", "pending_action": ""},
                clear_pending_confirmation=True,
            )
        if kind == ConfirmationKind.SENSITIVE_FIELDS.value:
            return QuoteDecision(
                action="ask_follow_up",
                message="请直接说明需要更正的姓名、证件号、车牌、VIN 或投保城市。",
                updates={"quote_stage": QuoteStage.COLLECTING_QUOTE_DATA.value},
                clear_pending_confirmation=True,
            )
        if kind == ConfirmationKind.PLAN_PATCH.value:
            return _consume_pending_patch(slots, slot_result)
        if kind == ConfirmationKind.ORDER_LINK_FINAL_PLAN.value:
            return QuoteDecision(
                action="quoted",
                message="已取消创建投保链接，当前报价仍会保留。",
                updates={"quote_stage": QuoteStage.QUOTED.value, "pending_order_link_digest": ""},
                clear_pending_confirmation=True,
            )
        return QuoteDecision(
            action="ask_follow_up",
            message="已暂停提交报价。你可以修改资料或方案后再继续。",
            updates={"quote_stage": QuoteStage.COLLECTING_QUOTE_DATA.value},
            clear_pending_confirmation=True,
        )
    if kind == ConfirmationKind.ORDER_LINK_FINAL_PLAN.value:
        if slot_result.control == "confirm":
            if _confirmation_invalidated(pending_confirmation, slots):
                return _ask_final_plan_confirmation(slots, invalidated=True)
            return _create_order_link_decision(slots, from_confirmation=True)
        parsed = parse_plan_turn(slot_result.raw_text, slots)
        if parsed.get("kind") == "patch":
            decision = _patch_decision_from_parsed(slots, parsed)
            return QuoteDecision(
                action=decision.action,
                message=decision.message,
                updates=decision.updates,
                clear_pending_confirmation=True,
                confirmation=decision.confirmation,
                tool_name=decision.tool_name,
                required_fields=decision.required_fields,
                metadata=decision.metadata,
            )
        if parsed.get("kind") == "qa":
            return QuoteDecision(
                action="quoted",
                message=str(parsed.get("message", "")),
                updates={"quote_stage": QuoteStage.QUOTED.value, "pending_order_link_digest": ""},
                clear_pending_confirmation=True,
            )
        if _confirmation_invalidated(pending_confirmation, slots):
            return _ask_final_plan_confirmation(slots, invalidated=True)
        return QuoteDecision(action="ask_confirmation", message=_confirmation_prompt(kind))
    if _confirmation_invalidated(pending_confirmation, slots):
        fields = pending_confirmation.get("fields", "")
        return QuoteDecision(
            action="ask_confirmation",
            message="刚才确认所绑定的资料已经变化，请重新确认当前信息。",
            clear_pending_confirmation=True,
            confirmation={
                "kind": kind,
                "digest": digest_for(slots, [field for field in fields.split(",") if field]),
                "fields": fields,
            },
        )
    if slot_result.control != "confirm":
        return QuoteDecision(
            action="ask_confirmation",
            message=_confirmation_prompt(kind),
        )
    if kind == ConfirmationKind.QUOTE_ENTRY.value:
        return _after_entry_confirmed(slots)
    if kind == ConfirmationKind.SENSITIVE_FIELDS.value:
        return QuoteDecision(
            action="run_precheck",
            message="敏感信息已确认，开始报价前校验。",
            updates={
                "quote_stage": QuoteStage.PRECHECKING.value,
                "sensitive_fields_confirmed": "true",
            },
            clear_pending_confirmation=True,
        )
    if kind == ConfirmationKind.QUOTE_SUBMIT.value:
        request_digest = canonical_request_digest(slots)
        if slots.get("quote_submitted_digest") in {request_digest, pending_confirmation.get("digest", "")} and slots.get("quote_id"):
            return QuoteDecision(
                action="quoted",
                message=f"本次资料已经提交过报价，报价号 {slots.get('quote_id')}，不会重复调用报价。",
                updates={"quote_stage": QuoteStage.QUOTED.value},
                clear_pending_confirmation=True,
            )
        return QuoteDecision(
            action="submit_quote",
            message="已确认提交报价。",
            updates={
                "quote_stage": QuoteStage.SUBMITTING.value,
                "quote_submit_confirmed": "true",
                "quote_request_digest": request_digest,
            },
            clear_pending_confirmation=True,
            tool_name="quote",
        )
    if kind == ConfirmationKind.PLAN_PATCH.value:
        return _consume_pending_patch(slots, slot_result)
    return QuoteDecision(action="pass")


def _after_entry_confirmed(slots: dict[str, Any], *, from_advice: bool = False) -> QuoteDecision:
    missing = missing_vehicle_fields(slots)
    if missing:
        return QuoteDecision(
            action="ask_follow_up",
            message=f"请补充：{_labels(missing)}。",
            updates={
                "active_process": "quote",
                "quote_stage": QuoteStage.COLLECTING_VEHICLE.value,
                "pending_action": "",
                "quote_entry_confirmed": "true",
            },
            clear_pending_confirmation=True,
            required_fields=missing,
        )
    return QuoteDecision(
        action="bind_vehicle",
        message="车辆信息已收到，先完成车辆绑定。",
        updates={
            "active_process": "quote",
            "quote_stage": QuoteStage.COLLECTING_VEHICLE.value,
            "pending_action": "",
            "quote_entry_confirmed": "true",
        },
        clear_pending_confirmation=True,
        tool_name="bind_vehicle",
        metadata={"from_advice": from_advice},
    )


def _next_collection_step(slots: dict[str, Any], *, source_text: str = "") -> QuoteDecision:
    vehicle_missing = missing_vehicle_fields(slots)
    if vehicle_missing:
        return QuoteDecision(
            action="ask_follow_up",
            message=f"请补充：{_labels(vehicle_missing)}。",
            updates={"active_process": "quote", "quote_stage": QuoteStage.COLLECTING_VEHICLE.value},
            required_fields=vehicle_missing,
        )

    if slots.get("vehicle_bound") != "true":
        return QuoteDecision(
            action="bind_vehicle",
            message="车辆信息已收到，先完成车辆绑定。",
            updates={"active_process": "quote", "quote_stage": QuoteStage.COLLECTING_VEHICLE.value},
            tool_name="bind_vehicle",
        )

    quote_missing = missing_quote_fields(slots)
    if quote_missing:
        return QuoteDecision(
            action="ask_follow_up",
            message=f"资料还不完整，请补充：{_labels(quote_missing)}。",
            updates={"active_process": "quote", "quote_stage": QuoteStage.COLLECTING_QUOTE_DATA.value},
            required_fields=quote_missing,
        )

    plan = ensure_canonical_plan(slots, source_text=source_text)
    return _ask_sensitive_confirmation(
        slots,
        message=f"已生成首版试算方案：{submit_summary(slots)}。请确认敏感信息摘要：{_masked_quote_summary(slots)}。确认后才会进入报价前校验。",
    )


def _ask_sensitive_confirmation(slots: dict[str, Any], *, message: str = "") -> QuoteDecision:
    digest = digest_for(slots, SENSITIVE_DIGEST_FIELDS)
    return QuoteDecision(
        action="ask_confirmation",
        message=message or f"请确认敏感信息摘要：{_masked_quote_summary(slots)}。确认后才会进入报价前校验。",
        updates={"active_process": "quote", "quote_stage": QuoteStage.AWAITING_SENSITIVE_CONFIRMATION.value},
        confirmation={
            "kind": ConfirmationKind.SENSITIVE_FIELDS.value,
            "digest": digest,
            "fields": ",".join(SENSITIVE_DIGEST_FIELDS),
        },
    )


def _handle_quoted_turn(slots: dict[str, Any], slot_result: SlotFillResult, *, intent_name: str) -> QuoteDecision:
    parsed = parse_plan_turn(slot_result.raw_text, slots)
    kind = parsed.get("kind")
    if kind == "patch":
        if _mentions_order_link(slot_result.raw_text) and _is_explicit_final_plan_selection(slot_result.raw_text):
            return QuoteDecision(
                action="ask_follow_up",
                message="这句话同时包含方案调整和投保链接创建，我会先停住避免误下单。请先单独确认方案调整，重新报价成功后再创建投保链接。",
            )
        return _patch_decision_from_parsed(slots, parsed)
    if kind == "qa":
        return QuoteDecision(action="quoted", message=str(parsed.get("message", "")))
    if kind == "clarify":
        return QuoteDecision(action="ask_follow_up", message=str(parsed.get("message", "")))
    if _is_explicit_final_plan_selection(slot_result.raw_text):
        return _create_order_link_decision(slots, from_confirmation=True)
    if intent_name == "send_order_link" or _mentions_order_link(slot_result.raw_text):
        return _ask_final_plan_confirmation(slots)
    if slot_result.control == "confirm":
        return QuoteDecision(
            action="quoted",
            message=f"当前报价仍有效，报价号 {slots.get('quote_id', '')}。如需下单，请明确说“发投保链接”；如需调整，请明确说出调整项。",
        )
    if kind == "invalid":
        return QuoteDecision(action="ask_follow_up", message=str(parsed.get("message", "")))
    return QuoteDecision(
        action="quoted",
        message=f"本次报价已完成，报价号 {slots.get('quote_id', '')}。可以提问保障内容，或明确说出方案调整项。",
    )


def _patch_decision_from_parsed(slots: dict[str, Any], parsed: dict[str, Any]) -> QuoteDecision:
    payload = pending_patch_payload(
        slots,
        parsed["patch"],
        lowering=bool(parsed.get("lowering")),
        rationale=str(parsed.get("rationale", "")),
    )
    if parsed.get("lowering"):
        return QuoteDecision(
            action="ask_confirmation",
            message=lowering_warning(slots, parsed["patch"]),
            updates={
                "quote_stage": QuoteStage.AWAITING_PATCH_CONFIRMATION.value,
                "pending_plan_patch": payload,
            },
            confirmation={
                "kind": ConfirmationKind.PLAN_PATCH.value,
                "digest": payload["digest"],
                "fields": "pending_plan_patch",
            },
        )

    plan = apply_plan_patch(slots, parsed["patch"], rationale=str(parsed.get("rationale", "")))
    request_digest = canonical_request_digest(slots)
    return QuoteDecision(
        action="ask_confirmation",
        message=(
            f"已生成 v{plan.get('version')} 调整方案：{submit_summary(slots)}。"
            "确认后提交重新试算，重复确认不会重复报价。"
        ),
        updates={
            "quote_stage": QuoteStage.AWAITING_SUBMIT_CONFIRMATION.value,
            "quote_request_digest": request_digest,
            "pending_plan_patch": "",
        },
        confirmation={
            "kind": ConfirmationKind.QUOTE_SUBMIT.value,
            "digest": request_digest,
            "fields": ",".join(SUBMIT_DIGEST_FIELDS),
        },
    )


def _handle_order_link_ready(slots: dict[str, Any], slot_result: SlotFillResult, *, intent_name: str) -> QuoteDecision:
    parsed = parse_plan_turn(slot_result.raw_text, slots)
    if parsed.get("kind") == "patch":
        return _handle_quoted_turn(slots, slot_result, intent_name=intent_name)
    if intent_name == "send_order_link" or _mentions_order_link(slot_result.raw_text) or _is_explicit_final_plan_selection(slot_result.raw_text):
        return _create_order_link_decision(slots, from_confirmation=True)
    if slot_result.control == "confirm":
        return QuoteDecision(
            action="order_link_ready",
            message="当前投保链接已生成。若要改方案，请明确说出调整项；调整并重报价后旧链接会失效。",
        )
    if parsed.get("kind") == "qa":
        return QuoteDecision(action="quoted", message=str(parsed.get("message", "")))
    return QuoteDecision(action="order_link_ready", message="当前投保链接已生成，当前报价仍有效。")


def _consume_pending_patch(slots: dict[str, Any], slot_result: SlotFillResult) -> QuoteDecision:
    pending = slots.get("pending_plan_patch")
    if not isinstance(pending, dict):
        return QuoteDecision(
            action="quoted",
            message="没有待确认的方案调整。可以重新说出要调整的保障项。",
            updates={"quote_stage": QuoteStage.QUOTED.value, "pending_plan_patch": ""},
            clear_pending_confirmation=True,
        )
    if slot_result.control == "deny":
        return QuoteDecision(
            action="quoted",
            message="已取消本次方案调整，保留上一版报价。",
            updates={"quote_stage": QuoteStage.QUOTED.value, "pending_plan_patch": ""},
            clear_pending_confirmation=True,
        )
    if slot_result.control != "confirm":
        patch = pending.get("patch", {})
        message = lowering_warning(slots, patch) if pending.get("lowering") else readable_patch_confirmation(slots, patch)
        return QuoteDecision(action="ask_confirmation", message=message)

    plan = apply_plan_patch(slots, pending.get("patch", {}), rationale=str(pending.get("rationale", "")))
    request_digest = canonical_request_digest(slots)
    return QuoteDecision(
        action="ask_confirmation",
        message=(
            f"已生成 v{plan.get('version')} 调整方案：{submit_summary(slots)}。"
            "请再次确认提交重新试算，重复确认不会重复报价。"
        ),
        updates={
            "quote_stage": QuoteStage.AWAITING_SUBMIT_CONFIRMATION.value,
            "quote_request_digest": request_digest,
            "pending_plan_patch": "",
        },
        clear_pending_confirmation=True,
        confirmation={
            "kind": ConfirmationKind.QUOTE_SUBMIT.value,
            "digest": request_digest,
            "fields": ",".join(SUBMIT_DIGEST_FIELDS),
        },
    )


def _ask_submit_confirmation(slots: dict[str, Any]) -> QuoteDecision:
    digest = canonical_request_digest(slots)
    return QuoteDecision(
        action="ask_confirmation",
        message=f"报价前校验已通过。请确认提交：{_masked_quote_summary(slots)}。{submit_summary(slots)}。重复确认不会重复报价。",
        updates={
            "active_process": "quote",
            "quote_stage": QuoteStage.AWAITING_SUBMIT_CONFIRMATION.value,
            "quote_request_digest": digest,
        },
        confirmation={
            "kind": ConfirmationKind.QUOTE_SUBMIT.value,
            "digest": digest,
            "fields": ",".join(SUBMIT_DIGEST_FIELDS),
        },
    )


def _ask_final_plan_confirmation(slots: dict[str, Any], *, invalidated: bool = False) -> QuoteDecision:
    precheck = _order_link_precheck(slots)
    if not precheck["ok"]:
        return QuoteDecision(
            action="quoted",
            message=precheck["message"],
            updates={"quote_stage": QuoteStage.QUOTED.value},
            clear_pending_confirmation=True,
        )
    digest = str(precheck["digest"])
    prefix = "刚才的报价或方案已变化，请重新确认当前最终方案。 " if invalidated else ""
    return QuoteDecision(
        action="ask_confirmation",
        message=(
            f"{prefix}当前最终方案摘要：方案 v{precheck['plan_version']}，保费 {precheck['premium']} 元，"
            f"报价有效期至 {precheck['expiry']}。确认后我会创建投保链接。"
        ),
        updates={
            "active_process": "quote",
            "quote_stage": QuoteStage.AWAITING_FINAL_PLAN_CONFIRMATION.value,
            "pending_order_link_digest": digest,
        },
        confirmation={
            "kind": ConfirmationKind.ORDER_LINK_FINAL_PLAN.value,
            "digest": digest,
            "fields": "quote_id,carrier,plan_version,plan_digest,request_digest,expiry",
        },
        metadata={"order_link_args": precheck["arguments"]},
    )


def _create_order_link_decision(slots: dict[str, Any], *, from_confirmation: bool = False) -> QuoteDecision:
    precheck = _order_link_precheck(slots)
    if not precheck["ok"]:
        return QuoteDecision(
            action="quoted",
            message=precheck["message"],
            updates={"quote_stage": QuoteStage.QUOTED.value},
            clear_pending_confirmation=True,
        )
    digest = str(precheck["digest"])
    if slots.get("order_link_status") in {"ready", "created"} and slots.get("order_link_final_digest") == digest:
        return QuoteDecision(
            action="order_link_ready",
            message=f"当前最终方案的投保链接已经生成：{slots.get('order_link', '')}",
            updates={"quote_stage": QuoteStage.ORDER_LINK_READY.value},
            clear_pending_confirmation=True,
        )
    return QuoteDecision(
        action="create_order_link",
        message="已确认当前最终方案，开始创建投保链接。" if from_confirmation else "",
        updates={
            "active_process": "quote",
            "quote_stage": QuoteStage.CREATING_ORDER_LINK.value,
            "order_link_status": "creating",
            "pending_order_link_digest": digest,
        },
        clear_pending_confirmation=True,
        tool_name="create_order_link",
        metadata={"order_link_args": precheck["arguments"]},
    )


def _order_link_precheck(slots: dict[str, Any]) -> dict[str, Any]:
    snapshot = slots.get("current_quote_snapshot")
    if not isinstance(snapshot, dict):
        return {"ok": False, "message": "还没有可用于创建投保链接的成功报价，请先完成正式报价。"}
    if slots.get("pending_plan_patch"):
        return {"ok": False, "message": "当前还有待确认的方案调整，需先完成调整并重新报价，不能直接创建投保链接。"}
    if snapshot.get("quote_status") != "success" or slots.get("quote_status") != "success":
        return {"ok": False, "message": "当前没有成功报价，需先重新报价后再创建投保链接。"}
    quote_id = str(snapshot.get("quote_id") or "")
    carrier = str(snapshot.get("carrier") or "")
    expiry = str(snapshot.get("expiry") or "")
    if not quote_id or not carrier:
        return {"ok": False, "message": "当前成功报价缺少必要标识，已停止创建投保链接，请重新报价或转人工。"}
    if not _expiry_is_valid(expiry):
        return {"ok": False, "message": "当前报价有效期无效或已过期，请先重新报价。"}
    plan = ensure_canonical_plan(slots)
    plan_version = str(plan.get("version") or slots.get("plan_version") or "")
    plan_digest = str(plan.get("digest") or "")
    request_digest = str(snapshot.get("request_digest") or "")
    if str(snapshot.get("version")) != plan_version or str(snapshot.get("plan_digest")) != plan_digest:
        return {"ok": False, "message": "当前方案版本与成功报价快照不一致，请先按最新方案重新报价。"}
    if request_digest != str(slots.get("quote_submitted_digest") or ""):
        return {"ok": False, "message": "当前报价请求摘要与已成功提交记录不一致，请先重新报价。"}
    if quote_id != str(slots.get("quote_id") or ""):
        return {"ok": False, "message": "当前报价标识与成功快照不一致，请先重新报价或转人工。"}
    payload = {
        "quote_id": quote_id,
        "carrier": carrier,
        "plan_version": plan_version,
        "plan_digest": plan_digest,
        "request_digest": request_digest,
        "expiry": expiry,
    }
    final_quote_digest = stable_order_digest(payload)
    arguments = {
        **payload,
        "final_quote_digest": final_quote_digest,
        "idempotency_key": f"order-link:{final_quote_digest}",
    }
    return {
        "ok": True,
        "message": "",
        "digest": final_quote_digest,
        "arguments": arguments,
        "plan_version": plan_version,
        "premium": snapshot.get("premium", slots.get("quote_total_premium", "")),
        "expiry": expiry,
    }


def stable_order_digest(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


def _expiry_is_valid(value: str) -> bool:
    if not value:
        return False
    try:
        return datetime.strptime(value, "%Y%m%d%H%M%S") > datetime.now()
    except ValueError:
        return False


def _mentions_order_link(text: str) -> bool:
    compact = "".join((text or "").split()).lower()
    return any(token in compact for token in ("投保链接", "下单链接", "购买链接", "支付链接", "发链接", "orderlink", "checkout", "pay"))


def _is_explicit_final_plan_selection(text: str) -> bool:
    compact = "".join((text or "").split()).lower()
    return any(token in compact for token in ("就这个", "就这份", "确定方案", "确认方案", "选这个", "按这个", "这个吧"))


def _confirmation_invalidated(pending_confirmation: dict[str, str], slots: dict[str, Any]) -> bool:
    kind = pending_confirmation.get("kind", "")
    if kind == ConfirmationKind.QUOTE_SUBMIT.value:
        if slots.get("quote_id") and slots.get("quote_submitted_digest") == pending_confirmation.get("digest", ""):
            return False
        return canonical_request_digest(slots) != pending_confirmation.get("digest")
    if kind == ConfirmationKind.PLAN_PATCH.value:
        pending = slots.get("pending_plan_patch")
        return not isinstance(pending, dict) or pending.get("digest") != pending_confirmation.get("digest")
    if kind == ConfirmationKind.ORDER_LINK_FINAL_PLAN.value:
        precheck = _order_link_precheck(slots)
        return not precheck.get("ok") or precheck.get("digest") != pending_confirmation.get("digest")
    fields = [field for field in pending_confirmation.get("fields", "").split(",") if field]
    if not fields:
        return False
    return digest_for(slots, fields) != pending_confirmation.get("digest")


def _has_confirmation(pending_confirmation: dict[str, str]) -> bool:
    return bool(pending_confirmation and pending_confirmation.get("kind"))


def _is_active(active_process: str, quote_stage: str) -> bool:
    return active_process == "quote" or quote_stage in {stage.value for stage in QuoteStage}


def _is_pending_entry_from_advice(pending_action: str, control: str) -> bool:
    return pending_action == "formal_quote" and control == "confirm"


def _confirmation_prompt(kind: str) -> str:
    prompts = {
        ConfirmationKind.QUOTE_ENTRY.value: "请确认是否进入正式报价流程。",
        ConfirmationKind.SENSITIVE_FIELDS.value: "请确认敏感信息无误，或直接说明需要更正的字段。",
        ConfirmationKind.QUOTE_SUBMIT.value: "请确认是否提交正式报价。",
        ConfirmationKind.PLAN_PATCH.value: "请确认是否应用这次方案调整。",
        ConfirmationKind.ORDER_LINK_FINAL_PLAN.value: "请确认是否选定当前最终方案并创建投保链接。",
    }
    return prompts.get(kind, "请确认是否继续。")


def _labels(fields: list[str]) -> str:
    return "、".join(FIELD_LABELS.get(field, field) for field in fields)


def _masked_quote_summary(slots: dict[str, Any], *, include_plan: bool = False) -> str:
    owner = str(slots.get("owner_name", ""))
    id_no = str(slots.get("id_no", ""))
    plate = str(slots.get("plate_no", ""))
    vin = str(slots.get("vin", ""))
    parts = [
        f"姓名={owner[:1]}{'*' * max(1, len(owner) - 1)}" if owner else "姓名=未填写",
        f"证件={id_no[:6]}********{id_no[-4:]}" if len(id_no) >= 10 else "证件=未填写",
        f"车牌={plate[:2]}***{plate[-2:]}" if len(plate) >= 4 else "车牌=未填写",
        f"VIN={vin[:3]}**********{vin[-4:]}" if len(vin) >= 8 else "VIN=未填写",
        f"城市={slots.get('areaCode', '') or '未填写'}",
    ]
    if include_plan:
        parts.append(submit_summary(slots))
    return "，".join(parts)
