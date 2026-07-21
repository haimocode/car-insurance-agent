from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any


CANONICAL_PLANS = {
    "basic",
    "standard_family",
    "vehicle_damage+tpl_300w",
    "enhanced_city",
}
DEFAULT_RECOMMENDED_PLAN = "standard_family"
CITY_CODES = {
    "广州": "440100",
    "广州市": "440100",
    "深圳": "440300",
    "深圳市": "440300",
    "北京": "110100",
    "北京市": "110100",
    "上海": "310100",
    "上海市": "310100",
    "杭州": "330100",
    "杭州市": "330100",
}
CITY_CODE_TO_NAME = {
    "440100": "广州",
    "440300": "深圳",
    "110100": "北京",
    "310100": "上海",
    "330100": "杭州",
}
QUOTE_SLOT_KEYS = {"plate_no", "vin", "owner_name", "id_no", "areaCode", "coverage_plan"}


@dataclass(frozen=True)
class SlotFillResult:
    slots: dict[str, str] = field(default_factory=dict)
    control: str = ""
    corrections: set[str] = field(default_factory=set)
    errors: list[str] = field(default_factory=list)
    raw_city_values: list[str] = field(default_factory=list)
    raw_text: str = ""

    @property
    def has_quote_slots(self) -> bool:
        return bool(QUOTE_SLOT_KEYS & set(self.slots))


def normalize_text(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "").strip()


def parse_slot_turn(user_input: str, current_slots: dict[str, Any] | None = None) -> SlotFillResult:
    current_slots = current_slots or {}
    text = normalize_text(user_input)
    compact = re.sub(r"\s+", "", text)
    lowered = text.lower()
    slots: dict[str, str] = {}
    corrections: set[str] = set()
    errors: list[str] = []

    control = parse_control(text)
    if _looks_like_correction(compact):
        corrections.update(QUOTE_SLOT_KEYS)

    plate = _extract_plate(text)
    if plate:
        slots["plate_no"] = plate
        if "车牌" in text or "牌照" in text:
            corrections.add("plate_no")

    vin = _extract_vin(text)
    if vin:
        slots["vin"] = vin
        corrections.add("vin") if "车架" in text or "VIN" in text.upper() else None

    owner = _extract_owner_name(text)
    if owner:
        slots["owner_name"] = owner
        corrections.add("owner_name") if "姓名" in text or "车主" in text or "名字" in text else None

    id_no = _extract_id_no(text)
    if id_no:
        slots["id_no"] = id_no
        corrections.add("id_no") if "证件" in text or "身份证" in text else None

    plan = _extract_plan(text, current_slots)
    if plan:
        slots["coverage_plan"] = plan
        corrections.add("coverage_plan") if any(word in text for word in ("改", "换", "方案")) else None

    city_code, city_errors, raw_cities = _extract_city(text)
    if city_code:
        slots["areaCode"] = city_code
        corrections.add("areaCode") if any(word in text for word in ("城市", "投保地", "改", "不是")) else None
    errors.extend(city_errors)

    area_match = re.search(r"(?:areaCode|AREA|城市代码|投保城市代码|城市码|地区代码)\s*[:=：]?\s*(\d{6})", text, re.I)
    if area_match:
        code = area_match.group(1)
        if code in CITY_CODE_TO_NAME:
            if slots.get("areaCode") and slots["areaCode"] != code:
                errors.append("城市信息冲突，请明确一个投保城市。")
            else:
                slots["areaCode"] = code
                corrections.add("areaCode")
        else:
            errors.append("暂不支持该投保城市代码，请提供广州、深圳、北京、上海或杭州。")

    if _mentions_unknown_city(text, raw_cities) and not slots.get("areaCode"):
        errors.append("暂不支持或无法识别该投保城市，请提供城市代码或广州、深圳、北京、上海、杭州。")

    return SlotFillResult(
        slots=slots,
        control=control,
        corrections=corrections,
        errors=_dedupe(errors),
        raw_city_values=raw_cities,
        raw_text=text,
    )


def parse_control(text: str) -> str:
    """Parse a standalone control utterance with cancellation taking precedence."""
    compact = re.sub(r"\s+", "", normalize_text(text))
    lowered = compact.lower()
    if compact in {"取消", "退出", "中止", "先不办了", "不用了", "不继续", "不要继续"} or compact.startswith(("不继续", "不用继续", "不要继续")):
        return "cancel"
    if compact in {"否", "不", "不是", "不确认", "不要", "不需要"} or lowered in {"no", "n", "deny", "cancel"}:
        return "deny"
    if compact in {"确认", "确认继续", "继续", "可以", "好的", "是的", "没问题", "确认无误", "信息无误"}:
        return "confirm"
    if "确认" in compact and any(word in compact for word in ("无误", "提交", "继续")):
        return "confirm"
    if lowered in {"yes", "y", "ok", "confirm"}:
        return "confirm"
    return ""


# Kept private alias for integrations that imported the old helper during the exercise.
def _parse_control(compact: str, lowered: str) -> str:
    return parse_control(compact)


def _looks_like_correction(compact: str) -> bool:
    return any(word in compact for word in ("改成", "改为", "更正", "纠正", "不是", "填错", "换成"))


def _extract_plate(text: str) -> str:
    normalized = normalize_text(text).upper()
    match = re.search(r"[\u4e00-\u9fa5][A-Z][A-Z0-9]{5,6}", normalized)
    if match:
        return match.group(0)
    ascii_match = re.search(r"\bPLATE\s*[:=]?\s*([A-Z]{1,3}-?[A-Z0-9]{5,8})\b", normalized)
    return ascii_match.group(1) if ascii_match else ""


def _extract_vin(text: str) -> str:
    match = re.search(r"\b[A-HJ-NPR-Z0-9]{17}\b", normalize_text(text).upper())
    return match.group(0) if match else ""


def _extract_id_no(text: str) -> str:
    match = re.search(r"(?:证件号|证件|身份证号|身份证|ID)\s*[:=：]?\s*([0-9]{17}[0-9Xx])", text)
    if not match:
        match = re.search(r"\b\d{17}[\dXx]\b", text)
    return match.group(1).upper() if match and match.lastindex else (match.group(0).upper() if match else "")


def _extract_owner_name(text: str) -> str:
    patterns = [
        r"(?:车主姓名|车主|姓名|名字|owner|name)\s*[:=：]?\s*([\u4e00-\u9fa5]{2,4})",
        r"(?:车主姓名|车主|姓名|名字|owner|name)\s*[:=：]?\s*([A-Za-z][A-Za-z\s]{1,30})(?=\s+(?:id|vin|plate|area|city)\b|$)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.I)
        if match:
            return match.group(1).strip()
    return ""


def _extract_plan(text: str, current_slots: dict[str, Any]) -> str:
    lowered = text.lower()
    compact = re.sub(r"\s+", "", text)
    if "交强险" in compact and any(token in compact for token in ("调高", "提高", "加保额", "加额度")):
        return ""
    if any(token in lowered for token in ("tpl_300w", "300w")) or any(token in compact for token in ("300万", "三者300", "三责300")):
        return "vehicle_damage+tpl_300w"
    if any(token in lowered for token in ("standard_family", "standard", "family")) or any(
        token in compact for token in ("标准", "家庭", "常规")
    ):
        return "standard_family"
    if any(token in lowered for token in ("basic",)) or any(token in compact for token in ("基础", "最低", "只买交强")):
        return "basic"
    if any(token in compact for token in ("城市增强", "增强")):
        return "enhanced_city"
    if any(token in compact for token in ("按刚才推荐的", "按推荐的", "刚才那个", "推荐方案")):
        recommended = str(current_slots.get("recommended_plan_code") or current_slots.get("coverage_plan") or "")
        return recommended if recommended in CANONICAL_PLANS else DEFAULT_RECOMMENDED_PLAN
    return ""


def _extract_city(text: str) -> tuple[str, list[str], list[str]]:
    compact = re.sub(r"\s+", "", text)
    raw: list[str] = []
    errors: list[str] = []
    affirmed: list[tuple[int, str, str]] = []
    for city, code in CITY_CODES.items():
        start = 0
        while True:
            index = compact.find(city, start)
            if index < 0:
                break
            raw.append(city)
            prefix = compact[max(0, index - 4):index]
            if not prefix.endswith(("不是", "不要", "别用", "非")):
                affirmed.append((index, city, code))
            start = index + len(city)
    if not affirmed:
        return "", errors, raw
    codes = {code for _, _, code in affirmed}
    if len(codes) > 1:
        # "不是深圳，是广州" is a correction, not a conflict.
        if "不是" in compact and any(word in compact for word in ("是", "改成", "改为")):
            affirmed.sort(key=lambda item: item[0])
            return affirmed[-1][2], errors, raw
        return "", ["城市信息冲突，请明确一个投保城市。"], raw
    return affirmed[-1][2], errors, raw


def _mentions_unknown_city(text: str, raw_cities: list[str]) -> bool:
    if raw_cities:
        return False
    if not any(word in text for word in ("城市", "投保地", "投保城市", "城市代码")):
        return False
    known_fragments = set(CITY_CODES) | set(CITY_CODE_TO_NAME)
    return not any(fragment in text for fragment in known_fragments)


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result
