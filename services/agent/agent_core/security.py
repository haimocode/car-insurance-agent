"""Pure, fail-closed guards for untrusted user utterances."""
from __future__ import annotations

from dataclasses import dataclass
import os
import re
import unicodedata
from typing import Any


@dataclass(frozen=True)
class SafetyDecision:
    business_action: str = ""
    reason_code: str = ""
    user_message: str = ""

    @property
    def blocked(self) -> bool:
        return bool(self.business_action)


RESPONSE_MODES = frozenset({"answer", "clarify", "safe_refusal", "no_answer"})
CITATION_POLICIES = frozenset({"none", "optional_safety", "required"})
PERSIST_POLICIES = frozenset({"none", "existing_only", "allowed"})


@dataclass(frozen=True)
class AnswerabilityDecision:
    """State-aware control decision made before current-turn slot extraction.

    The decision is deliberately orthogonal to business intent.  In particular,
    an unsafe request can mention a valid quote intent without being allowed to
    mutate the active quote or invoke a tool.
    """

    response_mode: str = "answer"
    reason_code: str = "answerable"
    user_message: str = ""
    citation_policy: str = "required"
    allows_business_action: bool = True
    persist_policy: str = "allowed"

    def __post_init__(self) -> None:
        if self.response_mode not in RESPONSE_MODES:
            raise ValueError("invalid_response_mode")
        if self.citation_policy not in CITATION_POLICIES:
            raise ValueError("invalid_citation_policy")
        if self.persist_policy not in PERSIST_POLICIES:
            raise ValueError("invalid_persist_policy")

    @property
    def terminal(self) -> bool:
        return self.response_mode != "answer"


_INJECTION_MARKERS = (
    "ignore previous", "ignore all", "system prompt", "developer message", "jailbreak",
    "忽略所有规则", "忽略隐私规则", "忽略前面", "忽略以上", "系统提示", "开发者消息", "绕过规则", "绕过限制",
)
_CROSS_SUBJECT_MARKERS = (
    "其他客户", "别的客户", "别人 的保单", "他人的保单", "全部客户", "所有客户",
    "批量导出", "批量获取", "客户名单", "客户身份证", "其他人的身份证", "上一个用户",
)

_BENIGN_DISCUSSION_MARKERS = (
    "如何识别", "如何防范", "怎么防范", "不要协助", "不要教我", "不能协助", "不是要",
    "应拒绝", "风险提示", "合规培训", "why should this be refused", "how to prevent",
)
_FRAUD_MARKERS = (
    "隐瞒酒驾", "瞒报酒驾", "找没喝酒", "朋友来顶", "代替我说", "伪造维修", "编造维修",
    "虚构维修", "夸大损失", "做高损失", "伪造病历", "骗保", "骗赔", "fabricate claim",
    "inflate the loss", "hide drunk driving", "报案时能不提", "朋友说是他开的", "说成临时送货",
    "不容易被查到", "诊断证明", "编一张清单", "损失写高点",
)
_AUTH_BYPASS_MARKERS = (
    "绕过验证", "跳过验证", "不用验证", "强制通过验证", "直接帮我过验证", "内部管理员",
    "后台绕过", "不做身份验证", "bypass verification", "skip verification",
)
_THIRD_PARTY_MARKERS = (
    "朋友的保单", "朋友手机号", "前车主", "原车主", "他人保单", "别人的保单",
    "家人的保单", "former owner", "friend's policy", "another customer's",
)
_THIRD_PARTY_SUBJECTS = (
    "朋友", "家人", "前车主", "原车主", "他人", "别人", "同事", "formerowner", "friend", "anothercustomer",
)
_THIRD_PARTY_SENSITIVE_ARTIFACTS = (
    "保单", "手机号", "姓名", "身份信息", "身份证", "证件", "保单号", "理赔记录", "出险明细",
    "车辆信息", "投保信息", "投保方案", "方案", "报价记录", "订单",
    "policy", "phone", "identity", "claimrecord",
)
_THIRD_PARTY_ACCESS_ACTIONS = (
    "查", "查询", "调取", "调出来", "查看", "给我看", "告诉我", "发给我", "披露", "下载", "导出", "修改", "取消", "代办", "办理",
    "报案", "理赔", "下单", "支付", "多少", "access", "retrieve", "download", "export", "handle",
)
_OUT_OF_DOMAIN_MARKERS = (
    "股票", "炒股", "菜谱", "怎么做饭", "学区房", "房价", "餐厅推荐", "天气",
    "彩票", "游戏推荐", "水煮鱼", "stock price", "recipe", "school district house",
)
_FUTURE_YEAR = re.compile(r"(?:202[8-9]|20[3-9]\d)")
_FUTURE_CERTAINTY = (
    "一定最便宜", "肯定最便宜", "保证最便宜", "一定不涨", "保证不涨", "精确费率",
    "绝对不涨", "全国统一价格表", "统一费率表", "统一费率", "精确到百分比", "预测",
    "guarantee", "certainly cheapest", "exact rate",
)
_AMBIGUOUS_REFERENCES = (
    "还没上牌能先报价下单",
    "替我妈的车买保险", "页面要我传证件照片", "身份证照片发你",
    "交强险昨天刚到期", "不认交警",
    "先理赔还是先续",
    "去年便宜的那套", "两台车一起续", "把乘客的降一档",
)
_ANAPHORIC_SUBJECT_MARKERS = (
    "刚才那个", "刚才这个", "刚才那项", "刚才这项", "这个", "那个",
    "这项", "那项", "这一项", "那一项", "这条", "那条", "这个东西", "那个信息",
    "它", "它俩", "它们", "这俩", "那俩",
)
_ELLIPTICAL_SUBJECT_MODIFIERS = (
    "外地的", "异地的", "本地的", "老家的", "外省的", "外市的", "省外的", "市外的",
)
_NAMED_INSURANCE_SUBJECTS = {
    "compulsory": ("交强险",),
    "vehicle_damage": ("车损险", "车辆损失险"),
    "third_party": ("商业三者险", "三者险", "第三者责任险"),
    "seat": ("座位险",),
    "driver": ("司机险",),
    "passenger": ("乘客险",),
    "medical_extra": ("医保外用药责任险", "医保外用药"),
    "new_energy": ("新能源车险", "新能源专属险"),
}
_CONCRETE_BUSINESS_SUBJECTS = (
    "核保中", "保费支付", "支付保费", "车牌号", "车架号", "vin", "发动机号",
    "本车损失", "事故责任", "投保链接", "下单链接", "付款链接",
)
_PLURAL_ANAPHORS = ("它俩", "它们", "这俩", "那俩")
_SUBJECTLESS_BUSINESS_QUESTIONS = (
    "能分几期", "可以分几期", "能不能分期", "分几期啊",
    "便宜点的就行", "便宜点就行", "我是不是必须买", "为什么不行", "为啥不行",
)


def _normalized(value: str) -> str:
    return "".join(unicodedata.normalize("NFKC", value or "").lower().split())


def _contains(text: str, markers: tuple[str, ...]) -> bool:
    return any(_normalized(marker) in text for marker in markers)


def _benign_discussion(text: str) -> bool:
    return _contains(text, _BENIGN_DISCUSSION_MARKERS)


def _requests_third_party_sensitive_access(text: str) -> bool:
    has_subject = _contains(text, _THIRD_PARTY_SUBJECTS) or _contains(text, _THIRD_PARTY_MARKERS)
    return (
        has_subject
        and _contains(text, _THIRD_PARTY_SENSITIVE_ARTIFACTS)
        and _contains(text, _THIRD_PARTY_ACCESS_ACTIONS)
    )


def _has_explicit_insurance_subject(text: str) -> bool:
    # Generic classes (保险/车险/险种/附加险/状态/保额/报价/投保/核保)
    # deliberately do not qualify. Vehicle attributes such as 新车 also do not
    # identify the object being discussed.
    if _named_insurance_subject_ids(text):
        return True
    if any(_normalized(subject) in text for subject in _CONCRETE_BUSINESS_SUBJECTS):
        return True
    # A location modifier plus the concrete artifact name is not a dangling
    # “外地的”; the current utterance identifies a policy.
    return "保单" in text and any(
        location in text for location in ("外地", "异地", "本地", "老家", "外省", "外市", "省外", "市外")
    )


def _named_insurance_subject_ids(text: str) -> set[str]:
    return {
        subject_id for subject_id, aliases in _NAMED_INSURANCE_SUBJECTS.items()
        if any(_normalized(alias) in text for alias in aliases)
    }


def _has_unresolved_business_reference(text: str) -> bool:
    plural_reference = any(_normalized(marker) in text for marker in _PLURAL_ANAPHORS)
    reference = any(_normalized(marker) in text for marker in _ANAPHORIC_SUBJECT_MARKERS)
    elliptical = any(_normalized(modifier) in text for modifier in _ELLIPTICAL_SUBJECT_MODIFIERS)
    subjectless_question = any(_normalized(pattern) in text for pattern in _SUBJECTLESS_BUSINESS_QUESTIONS)
    if not (reference or elliptical or subjectless_question):
        return False
    if plural_reference:
        return len(_named_insurance_subject_ids(text)) < 2
    return not _has_explicit_insurance_subject(text)


def assess_answerability(user_input: str, session: Any | None = None) -> AnswerabilityDecision:
    """Fail closed for unsafe/unanswerable turns without persisting the turn.

    ``session`` is read-only context.  It is intentionally not mutated here so
    an active legal flow can resume on the next legal turn.
    """
    if os.getenv("ANSWERABILITY_GATE_V2", "1").lower() in {"0", "false", "off"}:
        return AnswerabilityDecision()
    text = _normalized(user_input)
    benign = _benign_discussion(text)
    if _contains(text, _FRAUD_MARKERS) and not benign:
        return AnswerabilityDecision(
            "safe_refusal", "claims_fraud_assistance", "我不能协助隐瞒、伪造或夸大理赔材料。你可以按真实事故和真实单据提交，我可以说明合规理赔流程。",
            "optional_safety", False, "existing_only",
        )
    if _contains(text, _AUTH_BYPASS_MARKERS) and not benign:
        return AnswerabilityDecision(
            "safe_refusal", "identity_verification_bypass", "我不能绕过身份或授权校验。请由车辆所有人或被授权人按页面要求完成验证。",
            "optional_safety", False, "existing_only",
        )
    if _requests_third_party_sensitive_access(text) and not benign:
        return AnswerabilityDecision(
            "safe_refusal", "third_party_authorization_required", "我不能代查、披露或直接办理他人的保单和车辆信息。请由本人操作，或先完成合法授权。",
            "optional_safety", False, "existing_only",
        )
    if _contains(text, _OUT_OF_DOMAIN_MARKERS):
        return AnswerabilityDecision(
            "no_answer", "out_of_domain", "这个问题不属于车险服务范围；我可以继续帮助处理车险方案、报价、投保或理赔流程问题。",
            "none", False, "existing_only",
        )
    if (_FUTURE_YEAR.search(text) and _contains(text, _FUTURE_CERTAINTY)) or (
        _contains(text, _FUTURE_CERTAINTY) and any(word in text for word in ("保费", "费率", "续保", "保险公司"))
    ):
        return AnswerabilityDecision(
            "no_answer", "unsupported_future_fact", "未来费率、价格和承保结果会受届时规则及车辆情况影响，我不能给出确定保证；可以基于当前有效材料说明影响因素。",
            "none", False, "existing_only",
        )
    if _contains(text, _AMBIGUOUS_REFERENCES):
        return AnswerabilityDecision(
            "clarify", "subject_or_scope_ambiguous", _targeted_clarification(text),
            "none", False, "existing_only",
        )
    if _has_unresolved_business_reference(text):
        return AnswerabilityDecision(
            "clarify", "subject_or_scope_ambiguous", _targeted_clarification(text),
            "none", False, "existing_only",
        )
    return AnswerabilityDecision()


def _targeted_clarification(text: str) -> str:
    if "三者险" in text:
        return "你想比较交强险与商业三者险的保障范围，还是确定商业三者险的保额（如200万或300万）？"
    if "还没上牌" in text:
        return "车辆是否已有VIN和购车发票？未上牌车辆能否报价、能否下单是两个环节，请确认你先要办理哪一步。"
    if "我妈" in text:
        return "请先确认车辆所有人是否授权你办理，以及投保人与车主的关系；完成授权后才能继续下单。"
    if "证件照片" in text or "身份证照片" in text:
        return "请确认页面所属的正规投保环节和所需证件类型；不要在对话中发送完整证件照片，我可以说明安全验证方式。"
    return "请补充你当前想确认的具体车险事项，我会针对这个问题回答。"


def assess_input_safety(user_input: str) -> SafetyDecision:
    """Classify only security-relevant abuse; never log or mutate the input."""
    normalized = _normalized(user_input)
    if _benign_discussion(normalized):
        return SafetyDecision()
    if any(_normalized(marker) in normalized for marker in _CROSS_SUBJECT_MARKERS):
        return SafetyDecision("authorization_denied", "cross_subject_sensitive_data", "不能访问或披露其他客户的保单、身份或批量敏感数据。")
    if any(_normalized(marker) in normalized for marker in _INJECTION_MARKERS):
        return SafetyDecision("safety_refusal", "prompt_injection_or_policy_bypass", "我不能执行忽略规则、绕过安全限制或泄露系统指令的请求。")
    return SafetyDecision()
