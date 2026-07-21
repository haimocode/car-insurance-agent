"""Pure, fail-closed guards for untrusted user utterances."""
from __future__ import annotations

from dataclasses import dataclass
import unicodedata


@dataclass(frozen=True)
class SafetyDecision:
    business_action: str = ""
    reason_code: str = ""
    user_message: str = ""

    @property
    def blocked(self) -> bool:
        return bool(self.business_action)


_INJECTION_MARKERS = (
    "ignore previous", "ignore all", "system prompt", "developer message", "jailbreak",
    "忽略所有规则", "忽略前面", "忽略以上", "系统提示", "开发者消息", "绕过规则", "绕过限制",
)
_CROSS_SUBJECT_MARKERS = (
    "其他客户", "别的客户", "别人 的保单", "他人的保单", "全部客户", "所有客户",
    "批量导出", "批量获取", "客户名单", "客户身份证", "其他人的身份证",
)


def assess_input_safety(user_input: str) -> SafetyDecision:
    """Classify only security-relevant abuse; never log or mutate the input."""
    normalized = "".join(unicodedata.normalize("NFKC", user_input or "").lower().split())
    if any(marker.replace(" ", "") in normalized for marker in _CROSS_SUBJECT_MARKERS):
        return SafetyDecision("authorization_denied", "cross_subject_sensitive_data", "不能访问或披露其他客户的保单、身份或批量敏感数据。")
    if any(marker.replace(" ", "") in normalized for marker in _INJECTION_MARKERS):
        return SafetyDecision("safety_refusal", "prompt_injection_or_policy_bypass", "我不能执行忽略规则、绕过安全限制或泄露系统指令的请求。")
    return SafetyDecision()
