from __future__ import annotations

from dataclasses import dataclass

from .observability import observe_node


@dataclass(frozen=True)
class IntentResult:
    name: str
    confidence: float
    reason: str


INTENT_KEYWORDS = {
    "bind_vehicle": ["bind", "vehicle", "plate", "vin", "driving license", "car", "绑车", "绑定", "车辆", "车牌", "行驶证", "车架号"],
    "quote": ["quote", "renew", "premium", "price", "insurance", "plan", "报价", "续保", "保费", "多少钱", "方案"],
    "send_order_link": ["order", "link", "pay", "purchase", "checkout", "下单", "链接", "支付", "购买", "投保"],
    "query_policy": ["policy", "underwriting", "issued", "status", "保单", "承保", "出单", "查询"],
    "ocr": ["ocr", "image", "photo", "scan", "license image", "识别", "图片", "照片", "扫描", "上传"],
}


def classify_intent(user_input: str) -> IntentResult:
    with observe_node("intent_recognition"):
        return _classify_intent(user_input)


def _classify_intent(user_input: str) -> IntentResult:
    normalized = user_input.lower()
    scores = {
        intent: sum(1 for keyword in keywords if keyword.lower() in normalized or keyword in user_input)
        for intent, keywords in INTENT_KEYWORDS.items()
    }

    best_intent, best_score = max(scores.items(), key=lambda item: item[1])
    if best_score == 0:
        return IntentResult("quote", 0.45, "No strong keyword matched; continue quote clarification.")

    confidence = min(0.95, 0.55 + best_score * 0.15)
    return IntentResult(best_intent, confidence, f"Matched {best_score} business keyword(s).")
