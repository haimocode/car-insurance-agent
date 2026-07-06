from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class IntentResult:
    name: str
    confidence: float
    reason: str


INTENT_KEYWORDS = {
    "bind_vehicle": ["bind", "vehicle", "plate", "vin", "driving license", "car"],
    "quote": ["quote", "renew", "premium", "price", "insurance", "plan"],
    "plan_change": ["change plan", "modify plan", "coverage", "deductible", "liability", "third party"],
    "send_order_link": ["order", "link", "pay", "purchase", "checkout"],
    "query_policy": ["policy", "underwriting", "issued", "status"],
}

CN_INTENT_KEYWORDS = {
    "bind_vehicle": ["绑车", "绑定", "车辆", "车牌", "行驶证", "车架号"],
    "quote": ["报价", "续保", "保费", "多少钱", "方案"],
    "plan_change": ["改方案", "修改方案", "保障", "三者", "车损", "座位险"],
    "send_order_link": ["下单", "链接", "支付", "购买", "投保"],
    "query_policy": ["保单", "承保", "出单", "查询"],
}


def classify_intent(user_input: str) -> IntentResult:
    normalized = user_input.lower()
    if any(phrase in normalized for phrase in ["change plan", "modify plan"]) or any(
        phrase in user_input for phrase in ["改方案", "修改方案"]
    ):
        return IntentResult("plan_change", 0.90, "Matched explicit plan change phrase.")

    scores: dict[str, int] = {}
    for intent, keywords in INTENT_KEYWORDS.items():
        cn_keywords = CN_INTENT_KEYWORDS.get(intent, [])
        scores[intent] = sum(1 for keyword in keywords if keyword in normalized) + sum(
            1 for keyword in cn_keywords if keyword in user_input
        )

    best_intent, best_score = max(scores.items(), key=lambda item: item[1])
    if best_score == 0:
        return IntentResult("quote", 0.45, "No strong keyword matched; continue quote clarification.")

    confidence = min(0.95, 0.55 + best_score * 0.15)
    return IntentResult(best_intent, confidence, f"Matched {best_score} business keyword(s).")
