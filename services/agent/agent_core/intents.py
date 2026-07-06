from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class IntentResult:
    name: str
    confidence: float
    reason: str


INTENT_KEYWORDS = {
    "bind_vehicle": ["绑定", "车辆", "行驶证", "车牌", "vin", "车架号", "完善信息"],
    "quote": ["报价", "续保", "多少钱", "保费", "方案", "怎么买"],
    "send_order_link": ["下单", "链接", "支付", "投保", "购买"],
    "query_policy": ["保单", "承保", "电子保单", "查询", "出单"],
}


def classify_intent(user_input: str) -> IntentResult:
    normalized = user_input.lower()
    scores = {
        intent: sum(1 for keyword in keywords if keyword.lower() in normalized)
        for intent, keywords in INTENT_KEYWORDS.items()
    }
    best_intent, best_score = max(scores.items(), key=lambda item: item[1])

    if best_score == 0:
        return IntentResult(
            name="quote",
            confidence=0.45,
            reason="未命中强关键词，默认进入车险报价澄清流程。",
        )

    return IntentResult(
        name=best_intent,
        confidence=min(0.95, 0.55 + best_score * 0.15),
        reason=f"命中 {best_score} 个业务关键词。",
    )
