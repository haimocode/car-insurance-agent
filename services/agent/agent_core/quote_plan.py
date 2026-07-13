from __future__ import annotations

import copy
import hashlib
import json
import re
from datetime import UTC, datetime
from typing import Any


MAX_HISTORY = 10
DEFAULT_TPL_AMOUNT = 3_000_000


LEGACY_PLAN_LABELS = {
    "basic": "基础方案",
    "standard_family": "标准家庭方案",
    "vehicle_damage+tpl_300w": "车损 + 三者 300 万",
    "enhanced_city": "城市增强方案",
}


def stable_digest(value: Any, *, length: int = 16) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:length]


def update_need_profile(slots: dict[str, Any], text: str) -> dict[str, Any]:
    profile = _coerce_dict(slots.get("need_profile"))
    compact = re.sub(r"\s+", "", text or "")
    lowered = (text or "").lower()

    energy = _extract_energy(compact, lowered)
    if energy:
        profile["energy"] = energy
        slots["energy_type"] = energy

    usage = set(profile.get("usage", [])) if isinstance(profile.get("usage"), list) else set()
    if any(word in compact for word in ("城市通勤", "城市里开", "市区", "通勤", "上下班", "代步")):
        usage.add("city")
    if any(word in compact for word in ("高速", "长途", "跨城", "自驾")):
        usage.add("highway")
    if any(word in compact for word in ("家庭", "家用", "老人", "孩子", "接送")):
        usage.add("family")
    if usage:
        profile["usage"] = sorted(usage)

    budget = _extract_budget(compact, lowered)
    if budget:
        profile["budget"] = budget

    if any(word in compact for word in ("经常载人", "乘客", "家人坐", "多人", "带人")):
        profile["passenger"] = "frequent"
    elif any(word in compact for word in ("很少载人", "基本一个人", "单人通勤")):
        profile["passenger"] = "rare"

    preferences = set(profile.get("preferences", [])) if isinstance(profile.get("preferences"), list) else set()
    if "车损" in compact and any(word in compact for word in ("不要", "不买", "去掉", "取消")):
        preferences.add("no_vehicle_damage")
    if "车损" in compact and any(word in compact for word in ("要", "加", "需要", "保留")):
        preferences.add("vehicle_damage")
    if any(word in compact for word in ("道路救援", "救援")):
        preferences.add("road_rescue")
    if any(word in compact for word in ("医保外", "外用药")):
        preferences.add("medical_external")
    if preferences:
        profile["preferences"] = sorted(preferences)

    if profile:
        slots["need_profile"] = profile
    return profile


def ensure_canonical_plan(slots: dict[str, Any], *, source_text: str = "") -> dict[str, Any]:
    existing = _coerce_dict(slots.get("canonical_plan"))
    if existing.get("coverages"):
        _sync_legacy_plan(slots, existing)
        return existing

    profile = update_need_profile(slots, source_text) if source_text else _coerce_dict(slots.get("need_profile"))
    legacy = str(slots.get("coverage_plan") or slots.get("recommended_plan_code") or "")
    if legacy in LEGACY_PLAN_LABELS:
        plan = _plan_from_legacy(legacy, profile)
        plan["source"] = "legacy_migration"
    else:
        plan = _derive_plan(profile)
        plan["source"] = "derived_need_profile"

    version = int(slots.get("plan_version") or 0) or 1
    plan["version"] = version
    plan["parent_version"] = None
    _finalize_plan(plan)
    slots["canonical_plan"] = plan
    slots["plan_version"] = str(version)
    slots["current_quote_version"] = str(version)
    _append_history(slots, "plan_history", _history_entry(plan, patch={"type": "initial"}, rationale=plan["source"]))
    _sync_legacy_plan(slots, plan)
    return plan


def parse_plan_turn(text: str, slots: dict[str, Any]) -> dict[str, Any]:
    compact = re.sub(r"\s+", "", text or "")
    lowered = (text or "").lower()
    if not compact:
        return {"kind": "none"}

    if "交强险" in compact and any(word in compact for word in ("调高", "提高", "加保额", "加额度")):
        return {
            "kind": "clarify",
            "message": "交强险责任限额不能自定义调高。你是想把商业三者险调到 500 万吗？请明确说“三者险 500 万”。",
        }

    if _is_question(compact) and not _has_explicit_patch_verb(compact, lowered):
        return {"kind": "qa", "message": answer_plan_question(compact, slots)}

    if any(word in compact for word in ("撤销", "回退", "undo", "上一步")):
        return {"kind": "patch", "patch": {"type": "undo", "ops": [{"op": "undo"}]}, "lowering": False, "rationale": "撤销上一次方案调整"}

    ops: list[dict[str, Any]] = []
    lowering = False

    amount = _extract_tpl_amount(compact, lowered)
    if amount:
        current = _coverage_amount(_coerce_dict(slots.get("canonical_plan")), "third_party") or DEFAULT_TPL_AMOUNT
        ops.append({"op": "set_tpl", "amount": amount})
        lowering = lowering or amount < current

    if "车损" in compact:
        if any(word in compact for word in ("去掉", "取消", "不要", "不买", "删除", "移除")):
            ops.append({"op": "remove", "code": "vehicle_damage"})
            lowering = True
        elif any(word in compact for word in ("加", "增加", "加入", "恢复", "要买", "买上", "保留")):
            ops.append({"op": "add", "code": "vehicle_damage"})

    if any(word in compact for word in ("座位险", "车上人员", "乘客险", "司机险", "加座位", "加乘客")):
        ops.append({"op": "add", "code": "driver_seat"})
        ops.append({"op": "add", "code": "passenger_seat"})

    if any(word in compact for word in ("道路救援", "救援")) and any(word in compact for word in ("加", "要", "增加", "加入", "需要")):
        ops.append({"op": "add", "code": "road_rescue"})

    if any(word in compact for word in ("便宜点", "太贵", "更便宜", "降价", "省钱", "便宜些")) or lowered in {"cheaper", "make it cheaper"}:
        ops.append({"op": "cheaper"})
        lowering = True
    if any(word in compact for word in ("最低", "最省", "最低配", "只买必要", "最便宜")):
        ops.append({"op": "minimum"})
        lowering = True

    unique_ops = _dedupe_ops(ops)
    if not unique_ops:
        if _is_question(compact):
            return {"kind": "qa", "message": answer_plan_question(compact, slots)}
        return {"kind": "invalid", "message": "这个调整我不能直接识别。可以说“三者险 500 万”“加座位险”“加道路救援”“去掉车损险”“便宜点”或“撤销上一步”。"}

    patch = {"type": "adjustment", "ops": unique_ops}
    return {"kind": "patch", "patch": patch, "lowering": lowering, "rationale": _patch_rationale(patch)}


def apply_plan_patch(slots: dict[str, Any], patch: dict[str, Any], *, rationale: str = "") -> dict[str, Any]:
    current = copy.deepcopy(ensure_canonical_plan(slots))
    old_version = int(current.get("version") or slots.get("plan_version") or 1)

    if patch.get("type") == "undo":
        history = _coerce_list(slots.get("plan_history"))
        if len(history) < 2:
            return current
        target = copy.deepcopy(history[-2].get("plan") or current)
    else:
        target = copy.deepcopy(current)
        for op in patch.get("ops", []):
            _apply_op(target, op)

    new_version = old_version + 1
    target["version"] = new_version
    target["parent_version"] = old_version
    target["source"] = "patch"
    target["last_patch"] = patch
    _finalize_plan(target)
    slots["canonical_plan"] = target
    slots["plan_version"] = str(new_version)
    slots["current_quote_version"] = str(new_version)
    slots.pop("quote_request", None)
    slots.pop("quote_request_digest", None)
    slots.pop("quote_submitted_digest", None)
    if slots.get("order_link_status") in {"ready", "created"}:
        slots["order_link_status"] = "superseded"
    slots.pop("pending_order_link_digest", None)
    slots.pop("order_link_final_digest", None)
    _append_history(slots, "plan_history", _history_entry(target, patch=patch, rationale=rationale or _patch_rationale(patch)))
    _sync_legacy_plan(slots, target)
    return target


def pending_patch_payload(slots: dict[str, Any], patch: dict[str, Any], *, lowering: bool, rationale: str) -> dict[str, Any]:
    base = ensure_canonical_plan(slots)
    payload = {
        "base_version": int(base.get("version") or slots.get("plan_version") or 1),
        "base_digest": base.get("digest", stable_digest(base)),
        "patch": patch,
        "lowering": bool(lowering),
        "rationale": rationale,
    }
    payload["digest"] = stable_digest(payload)
    return payload


def plan_digest_fields(slots: dict[str, Any]) -> list[str]:
    ensure_canonical_plan(slots)
    return ["plate_no", "vin", "owner_name", "id_no", "areaCode", "canonical_plan"]


def canonical_request_digest(slots: dict[str, Any], risk_list: list[dict[str, Any]] | None = None) -> str:
    plan = ensure_canonical_plan(slots)
    payload = {
        "plate_no": slots.get("plate_no", ""),
        "vin": slots.get("vin", ""),
        "owner_name": slots.get("owner_name", ""),
        "id_no": slots.get("id_no", ""),
        "areaCode": slots.get("areaCode", ""),
        "plan_digest": plan.get("digest"),
        "riskList": risk_list or risk_list_for_plan(plan),
    }
    return stable_digest(payload)


def risk_list_for_plan(plan: dict[str, Any]) -> list[dict[str, Any]]:
    risks: list[dict[str, Any]] = []
    coverages = {item["code"]: item for item in plan.get("coverages", []) if isinstance(item, dict)}
    risks.append({
        "riskCode": "PCR04",
        "riskName": "交强险",
        "clauseTypeCode": "PCR0401",
        "kindItemList": [{"kindCode": "PCR040101", "kindName": "交强险", "sumAmount": 122_000}],
        "timeModifiableFlag": 1,
    })
    if "vehicle_damage" in coverages:
        risks.append({
            "riskCode": "DEMO_CAR_DAMAGE",
            "riskName": "机动车损失保险",
            "kindItemList": [{"kindCode": "DEMO_CAR_DAMAGE_MAIN", "kindName": "车损险"}],
        })
    third_party = coverages.get("third_party")
    if third_party:
        risks.append({
            "riskCode": "DEMO_THIRD_PARTY",
            "riskName": "第三者责任保险",
            "kindItemList": [{"kindCode": "DEMO_TPL", "kindName": "三者险", "sumAmount": int(third_party.get("amount") or DEFAULT_TPL_AMOUNT)}],
        })
    if "driver_seat" in coverages:
        risks.append({
            "riskCode": "DEMO_DRIVER_SEAT",
            "riskName": "车上司机责任险",
            "kindItemList": [{"kindCode": "DEMO_DRIVER_SEAT_MAIN", "kindName": "司机座位"}],
        })
    if "passenger_seat" in coverages:
        risks.append({
            "riskCode": "DEMO_PASSENGER_SEAT",
            "riskName": "车上乘客责任险",
            "kindItemList": [{"kindCode": "DEMO_PASSENGER_SEAT_MAIN", "kindName": "乘客座位"}],
        })
    if "medical_external" in coverages:
        risks.append({
            "riskCode": "DEMO_EXTRA_MEDICAL",
            "riskName": "医保外用药责任险",
            "kindItemList": [{"kindCode": "DEMO_EXTRA_MEDICAL_MAIN", "kindName": "医保外用药"}],
        })
    if "road_rescue" in coverages:
        risks.append({
            "riskCode": "DEMO_ROAD_RESCUE",
            "riskName": "道路救援服务",
            "kindItemList": [{"kindCode": "DEMO_ROAD_RESCUE_MAIN", "kindName": "道路救援"}],
        })
    return risks


def summarize_plan(plan: dict[str, Any]) -> str:
    parts = []
    for item in plan.get("coverages", []):
        code = item.get("code")
        if code == "third_party":
            parts.append(f"三者险 {_format_amount(int(item.get('amount') or DEFAULT_TPL_AMOUNT))}")
        elif code == "compulsory":
            parts.append("交强险")
        else:
            parts.append(str(item.get("name") or code))
    return "、".join(parts)


def summarize_assumptions(plan: dict[str, Any]) -> str:
    assumptions = [str(item) for item in plan.get("assumptions", []) if item]
    omitted = [str(item) for item in plan.get("omitted", []) if item]
    parts = []
    if assumptions:
        parts.append("默认假设：" + "；".join(assumptions))
    if omitted:
        parts.append("暂未纳入：" + "；".join(omitted))
    return "。".join(parts)


def submit_summary(slots: dict[str, Any]) -> str:
    plan = ensure_canonical_plan(slots)
    label = "首版试算" if int(plan.get("version") or 1) == 1 else f"第 {plan.get('version')} 版试算"
    assumptions = summarize_assumptions(plan)
    return f"{label}：{summarize_plan(plan)}" + (f"。{assumptions}" if assumptions else "")


def format_quote_success(slots: dict[str, Any], *, requote: bool = False) -> str:
    plan = ensure_canonical_plan(slots)
    premium = slots.get("quote_total_premium", "")
    quote_id = slots.get("quote_id", "")
    expiry = slots.get("quote_expired_time", "")
    tax = slots.get("tax_summary", "")
    assumptions = summarize_assumptions(plan)
    examples = "可继续说“三者险 500 万”“加座位险”“加道路救援”“便宜点”或“撤销上一步”。"
    if requote:
        history = _coerce_list(slots.get("quote_history"))
        latest = history[-1] if history else {}
        delta = latest.get("delta")
        delta_text = _format_delta(delta)
        return (
            f"已按“{latest.get('rationale', '本次调整')}”重新试算，当前版本 v{plan.get('version')}。"
            f"新保费 {premium} 元{delta_text}，报价号 {quote_id}"
            f"{f'，有效期至 {expiry}' if expiry else ''}。保障为：{summarize_plan(plan)}。"
            f"{f'{tax}。' if tax else ''}{assumptions}。{examples}"
        )
    return (
        f"首版试算完成，总保费 {premium} 元，报价号 {quote_id}"
        f"{f'，有效期至 {expiry}' if expiry else ''}。保障为：{summarize_plan(plan)}。"
        f"{f'{tax}。' if tax else ''}{assumptions}。{examples}"
    )


def record_quote_success(slots: dict[str, Any], data: dict[str, Any]) -> None:
    plan = ensure_canonical_plan(slots)
    previous = _coerce_dict(slots.get("current_quote_snapshot"))
    old_premium = _to_float(previous.get("premium")) if previous else None
    new_premium = _to_float(data.get("quote_total_premium") or slots.get("quote_total_premium"))
    patch = plan.get("last_patch") or {"type": "initial"}
    entry = {
        "version": int(plan.get("version") or slots.get("plan_version") or 1),
        "parent": plan.get("parent_version"),
        "plan_digest": plan.get("digest"),
        "request_digest": slots.get("quote_request_digest", ""),
        "patch": patch,
        "rationale": _patch_rationale(patch),
        "quote_id": data.get("quote_id") or slots.get("quote_id", ""),
        "premium": data.get("quote_total_premium") or slots.get("quote_total_premium", ""),
        "delta": None if old_premium is None or new_premium is None else round(new_premium - old_premium, 2),
        "timestamp": datetime.now(UTC).strftime("%Y%m%d%H%M%S"),
    }
    _append_history(slots, "quote_history", entry)
    slots["current_quote_snapshot"] = {
        "version": entry["version"],
        "plan_version": str(entry["version"]),
        "plan_digest": entry["plan_digest"],
        "request_digest": entry["request_digest"],
        "quote_id": entry["quote_id"],
        "quote_no": data.get("quote_no") or slots.get("quote_no", entry["quote_id"]),
        "quote_status": data.get("quote_status") or slots.get("quote_status", ""),
        "carrier": data.get("carrier") or slots.get("carrier", ""),
        "expiry": data.get("quote_expired_time") or slots.get("quote_expired_time", ""),
        "premium": entry["premium"],
    }
    slots["current_quote_version"] = str(entry["version"])
    slots["order_link_status"] = "not_created"
    slots.pop("order_link", None)
    slots.pop("order_link_token", None)
    slots.pop("order_link_final_digest", None)
    slots.pop("pending_order_link_digest", None)


def answer_plan_question(compact: str, slots: dict[str, Any]) -> str:
    plan = ensure_canonical_plan(slots)
    if any(word in compact for word in ("为什么贵", "为啥贵", "贵在哪里", "怎么这么贵")):
        return f"保费主要受车型、出险记录、城市、车损险和三者险额度影响。当前试算保障为：{summarize_plan(plan)}。这只是解释，不会重新报价。"
    if any(word in compact for word in ("保什么", "包含什么", "覆盖什么", "都有什么")):
        return f"当前版本包含：{summarize_plan(plan)}。{summarize_assumptions(plan)}"
    if "车损" in compact:
        return "车损险主要覆盖本车碰撞、自然灾害等造成的维修风险。要删除它请明确说“去掉车损险”；单纯提问不会改方案。"
    if any(word in compact for word in ("三者", "第三者", "TPL", "tpl")):
        return "三者险用于第三方人伤和财产损失责任，当前额度以方案页展示为准。需要调整可以说“三者险 500 万”或“三者险 300 万”。"
    return "我可以解释当前保障内容，也可以按明确指令调整方案。提问不会触发重新报价。"


def lowering_warning(slots: dict[str, Any], patch: dict[str, Any]) -> str:
    current = ensure_canonical_plan(slots)
    return (
        f"这个调整会降低保障。当前为：{summarize_plan(current)}。"
        f"降低后可能减少本车维修或第三方责任覆盖，出险时自付风险会增加。"
        f"如果确认接受这个保障缺口，请回复“确认”。"
    )


def readable_patch_confirmation(slots: dict[str, Any], patch: dict[str, Any]) -> str:
    current = ensure_canonical_plan(slots)
    return f"将按“{_patch_rationale(patch)}”调整当前 v{current.get('version')} 方案，确认后进入重新试算确认。请回复“确认”。"


def _derive_plan(profile: dict[str, Any]) -> dict[str, Any]:
    budget = profile.get("budget")
    usage = set(profile.get("usage", [])) if isinstance(profile.get("usage"), list) else set()
    passenger = profile.get("passenger")
    preferences = set(profile.get("preferences", [])) if isinstance(profile.get("preferences"), list) else set()
    tpl_amount = 5_000_000 if budget == "protection" or "highway" in usage or "family" in usage else 3_000_000
    if budget == "cheap":
        tpl_amount = 2_000_000

    coverages = [_coverage("compulsory"), _coverage("third_party", amount=tpl_amount)]
    include_damage = "no_vehicle_damage" not in preferences and budget != "cheap"
    if include_damage or "vehicle_damage" in preferences:
        coverages.insert(1, _coverage("vehicle_damage"))
    if passenger == "frequent" or "family" in usage or budget != "cheap":
        coverages.extend([_coverage("driver_seat"), _coverage("passenger_seat")])
    if budget == "protection" or "highway" in usage or "medical_external" in preferences:
        coverages.append(_coverage("medical_external"))
    if "road_rescue" in preferences or profile.get("energy") == "new_energy" or "highway" in usage:
        coverages.append(_coverage("road_rescue"))

    assumptions = []
    if not budget:
        assumptions.append("未说明预算，按均衡保障生成首版试算")
    if not profile.get("energy"):
        assumptions.append("未说明能源类型，先按通用家用车处理")
    if not usage:
        assumptions.append("未说明用车场景，先按城市通勤/家用处理")
    omitted = []
    for code, label in (("medical_external", "医保外用药责任险"), ("road_rescue", "道路救援服务")):
        if code not in {item["code"] for item in coverages}:
            omitted.append(label)
    return {"profile": profile, "coverages": _dedupe_coverages(coverages), "assumptions": assumptions, "omitted": omitted}


def _plan_from_legacy(code: str, profile: dict[str, Any]) -> dict[str, Any]:
    if code == "basic":
        coverages = [_coverage("compulsory")]
    elif code == "vehicle_damage+tpl_300w":
        coverages = [_coverage("compulsory"), _coverage("vehicle_damage"), _coverage("third_party", amount=3_000_000)]
    elif code == "enhanced_city":
        coverages = [
            _coverage("compulsory"),
            _coverage("vehicle_damage"),
            _coverage("third_party", amount=3_000_000),
            _coverage("driver_seat"),
            _coverage("passenger_seat"),
            _coverage("medical_external"),
            _coverage("road_rescue"),
        ]
    else:
        coverages = [
            _coverage("compulsory"),
            _coverage("vehicle_damage"),
            _coverage("third_party", amount=3_000_000),
            _coverage("driver_seat"),
            _coverage("passenger_seat"),
        ]
    return {
        "profile": profile,
        "legacy_code": code,
        "coverages": coverages,
        "assumptions": [f"由旧方案“{LEGACY_PLAN_LABELS.get(code, '标准方案')}”兼容迁移为结构化方案"],
        "omitted": [],
    }


def _apply_op(plan: dict[str, Any], op: dict[str, Any]) -> None:
    code = op.get("code")
    if op.get("op") == "set_tpl":
        _set_coverage(plan, _coverage("third_party", amount=int(op.get("amount") or DEFAULT_TPL_AMOUNT)))
    elif op.get("op") == "add" and code:
        _set_coverage(plan, _coverage(str(code)))
    elif op.get("op") == "remove" and code:
        plan["coverages"] = [item for item in plan.get("coverages", []) if item.get("code") != code]
    elif op.get("op") == "cheaper":
        _set_coverage(plan, _coverage("third_party", amount=2_000_000))
        plan["coverages"] = [item for item in plan.get("coverages", []) if item.get("code") in {"compulsory", "vehicle_damage", "third_party"}]
    elif op.get("op") == "minimum":
        plan["coverages"] = [_coverage("compulsory"), _coverage("third_party", amount=2_000_000)]


def _coverage(code: str, *, amount: int | None = None) -> dict[str, Any]:
    names = {
        "compulsory": "交强险",
        "vehicle_damage": "车损险",
        "third_party": "三者险",
        "driver_seat": "司机座位险",
        "passenger_seat": "乘客座位险",
        "medical_external": "医保外用药责任险",
        "road_rescue": "道路救援服务",
    }
    item: dict[str, Any] = {"code": code, "name": names.get(code, code)}
    if code == "compulsory":
        item["amount"] = 122_000
    if code == "third_party":
        item["amount"] = amount or DEFAULT_TPL_AMOUNT
    return item


def _set_coverage(plan: dict[str, Any], coverage: dict[str, Any]) -> None:
    coverages = [item for item in plan.get("coverages", []) if item.get("code") != coverage["code"]]
    coverages.append(coverage)
    order = ["compulsory", "vehicle_damage", "third_party", "driver_seat", "passenger_seat", "medical_external", "road_rescue"]
    plan["coverages"] = sorted(coverages, key=lambda item: order.index(item["code"]) if item.get("code") in order else 99)


def _finalize_plan(plan: dict[str, Any]) -> None:
    plan["coverages"] = _dedupe_coverages(plan.get("coverages", []))
    included = {item.get("code") for item in plan["coverages"]}
    plan["omitted"] = [
        label
        for code, label in (("medical_external", "医保外用药责任险"), ("road_rescue", "道路救援服务"))
        if code not in included
    ]
    digest_payload = {
        key: value
        for key, value in plan.items()
        if key not in {"digest", "version", "parent_version", "source", "last_patch"}
    }
    plan["digest"] = stable_digest(digest_payload)


def _history_entry(plan: dict[str, Any], *, patch: dict[str, Any], rationale: str) -> dict[str, Any]:
    return {
        "version": int(plan.get("version") or 1),
        "parent": plan.get("parent_version"),
        "plan_digest": plan.get("digest"),
        "patch": patch,
        "rationale": rationale,
        "plan": copy.deepcopy(plan),
    }


def _append_history(slots: dict[str, Any], key: str, entry: dict[str, Any]) -> None:
    history = _coerce_list(slots.get(key))
    if history and history[-1].get("version") == entry.get("version") and history[-1].get("plan_digest") == entry.get("plan_digest"):
        slots[key] = history[-MAX_HISTORY:]
        return
    history.append(entry)
    slots[key] = history[-MAX_HISTORY:]


def _sync_legacy_plan(slots: dict[str, Any], plan: dict[str, Any]) -> None:
    codes = {item.get("code") for item in plan.get("coverages", [])}
    tpl = _coverage_amount(plan, "third_party")
    if codes == {"compulsory"}:
        slots["coverage_plan"] = "basic"
    elif {"compulsory", "vehicle_damage", "third_party"} <= codes and tpl == 3_000_000 and not {"driver_seat", "passenger_seat", "medical_external", "road_rescue"} & codes:
        slots["coverage_plan"] = "vehicle_damage+tpl_300w"
    elif "road_rescue" in codes or "medical_external" in codes:
        slots["coverage_plan"] = "enhanced_city"
    else:
        slots["coverage_plan"] = "standard_family"


def _extract_energy(compact: str, lowered: str) -> str:
    if any(word in compact for word in ("新能源", "纯电", "电车", "电动车")) or "ev" in lowered:
        return "new_energy"
    if any(word in compact for word in ("混动", "插混", "增程", "油电")):
        return "hybrid_unspecified"
    if any(word in compact for word in ("油车", "燃油")):
        return "fuel"
    return ""


def _extract_budget(compact: str, lowered: str) -> str:
    if any(word in compact for word in ("便宜", "省钱", "低预算", "预算低", "最低", "最省")) or "cheap" in lowered:
        return "cheap"
    if any(word in compact for word in ("全面", "高保障", "高保额", "保障高", "保护好", "不差钱")):
        return "protection"
    if any(word in compact for word in ("均衡", "平衡", "适中", "常规")) or "balanced" in lowered:
        return "balanced"
    return ""


def _extract_tpl_amount(compact: str, lowered: str) -> int | None:
    if not any(token in compact.lower() for token in ("三者", "三责", "第三者", "tpl")) and "tpl" not in lowered:
        return None
    if any(token in lowered for token in ("5m", "500m", "tpl500")) or any(token in compact for token in ("500万", "五百万", "五百")):
        return 5_000_000
    if any(token in lowered for token in ("3m", "300m", "tpl300")) or any(token in compact for token in ("300万", "三百万", "三百")):
        return 3_000_000
    if any(token in lowered for token in ("2m", "200m", "tpl200")) or any(token in compact for token in ("200万", "二百万", "两百万", "二百")):
        return 2_000_000
    return None


def _coverage_amount(plan: dict[str, Any], code: str) -> int | None:
    for item in plan.get("coverages", []):
        if item.get("code") == code and item.get("amount") is not None:
            return int(item["amount"])
    return None


def _is_question(compact: str) -> bool:
    return any(mark in compact for mark in ("?", "？", "吗", "么", "为什么", "什么", "怎么", "不用买吗", "贵在哪里"))


def _has_explicit_patch_verb(compact: str, lowered: str) -> bool:
    return any(word in compact for word in ("去掉", "取消", "删除", "移除", "调到", "改成", "改为", "加上", "增加", "便宜点", "最低")) or lowered in {"cheaper", "undo"}


def _dedupe_ops(ops: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    result: list[dict[str, Any]] = []
    for op in ops:
        key = json.dumps(op, ensure_ascii=False, sort_keys=True)
        if key not in seen:
            seen.add(key)
            result.append(op)
    return result


def _dedupe_coverages(coverages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for item in coverages:
        if isinstance(item, dict) and item.get("code"):
            result[str(item["code"])] = item
    order = ["compulsory", "vehicle_damage", "third_party", "driver_seat", "passenger_seat", "medical_external", "road_rescue"]
    return sorted(result.values(), key=lambda item: order.index(item["code"]) if item.get("code") in order else 99)


def _patch_rationale(patch: dict[str, Any]) -> str:
    if patch.get("type") == "undo":
        return "撤销上一次调整"
    parts = []
    for op in patch.get("ops", []):
        if op.get("op") == "set_tpl":
            parts.append(f"三者险调到 {_format_amount(int(op.get('amount') or DEFAULT_TPL_AMOUNT))}")
        elif op.get("op") == "add":
            parts.append(f"增加{_coverage(str(op.get('code'))).get('name')}")
        elif op.get("op") == "remove":
            parts.append(f"移除{_coverage(str(op.get('code'))).get('name')}")
        elif op.get("op") == "cheaper":
            parts.append("降低部分附加保障并调整为更省钱方案")
        elif op.get("op") == "minimum":
            parts.append("调整为最低必要保障")
    return "、".join(parts) or "方案调整"


def _format_amount(amount: int) -> str:
    if amount % 10_000 == 0:
        return f"{amount // 10_000} 万"
    return f"{amount} 元"


def _format_delta(delta: Any) -> str:
    value = _to_float(delta)
    if value is None:
        return ""
    if value > 0:
        return f"，比上一版增加 {value:g} 元"
    if value < 0:
        return f"，比上一版减少 {abs(value):g} 元"
    return "，与上一版持平"


def _to_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _coerce_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip().startswith("{"):
        try:
            data = json.loads(value)
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def _coerce_list(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, str) and value.strip().startswith("["):
        try:
            data = json.loads(value)
            return data if isinstance(data, list) else []
        except json.JSONDecodeError:
            return []
    return []
