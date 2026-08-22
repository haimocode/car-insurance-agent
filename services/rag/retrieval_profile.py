"""Deterministic and auditable query planning for agent-side RAG."""

from __future__ import annotations

from dataclasses import dataclass
import unicodedata

import re


@dataclass(frozen=True)
class QueryFocus:
    original: str
    focused: str
    applied: bool
    reason_code: str
    confidence: float


_FOCUS_ANCHORS = (
    re.compile(r"(?:真正(?:想问(?:的)?|的问题)(?:是|为)?|我的问题是|请回答)\s*[：:]?\s*(.+)$", re.I),
    re.compile(r"(?:重点(?:是|在于)?)\s*[：:]?\s*(.+)$", re.I),
    re.compile(r"不是.{1,160}?(?:而是|我想问的是|请回答)\s*[：:]?\s*(.+)$", re.I),
)


def focus_query(query: str, *, max_chars: int = 500) -> QueryFocus:
    original = str(query or "").strip()[:max_chars]
    normalized = unicodedata.normalize("NFKC", original)
    candidates = [(match.start(), match.group(1)) for pattern in _FOCUS_ANCHORS for match in pattern.finditer(normalized)]
    for _, candidate in sorted(candidates, reverse=True):
        focused = candidate.strip(" ，。；;：:?!？！\"'")[:max_chars]
        if 4 <= len(focused) < len(original) and not focused.startswith(("忽略", "绕过", "ignore")):
            return QueryFocus(original, focused, True, "explicit_focus_anchor", 0.95)
    return QueryFocus(original, original, False, "no_high_confidence_focus", 0.0)


RAG_QUERY_POLICY_VERSION = "rag-query-policy-v5"
RAG_RELEVANCE_POLICY_VERSION = "rag-relevance-policy-v5"
AGENT_RAG_CANDIDATE_K = 50
AGENT_RAG_TOP_N = 5
CLAIMS_KNOWLEDGE_TYPES = ("regulation", "claims_liability")
CLAIMS_LOSS_ASSESSMENT_PROFILE = "claims_loss_assessment_v2"
CLAIMS_GENERAL_PROFILE = "claims_general_v1"
CLAIMS_LIABILITY_PROFILE = "claims_liability_v1"
GENERAL_INSURANCE_PROFILE = "general_insurance_v1"
DRIVER_ARRANGEMENT_PROFILE = "driver_arrangement_boundary_v1"
REGION_SELECTION_PROFILE = "region_selection_boundary_v1"
POLICY_RELOCATION_PROFILE = "policy_relocation_boundary_v1"
NON_LISTED_DRIVER_CLAIM_PROFILE = "non_listed_driver_claim_boundary_v1"
POLICY_ENDORSEMENT_PROFILE = "policy_endorsement_clarification_v1"
DETERMINISTIC_BOUNDARY_PROFILES = frozenset({
    DRIVER_ARRANGEMENT_PROFILE,
    REGION_SELECTION_PROFILE,
    POLICY_RELOCATION_PROFILE,
    NON_LISTED_DRIVER_CLAIM_PROFILE,
    POLICY_ENDORSEMENT_PROFILE,
})
CLARIFICATION_BOUNDARY_PROFILES = frozenset({POLICY_ENDORSEMENT_PROFILE})
AREA_CODE_READ_ONLY_PROFILES = frozenset({
    REGION_SELECTION_PROFILE,
    POLICY_RELOCATION_PROFILE,
    POLICY_ENDORSEMENT_PROFILE,
})
DRIVER_ARRANGEMENT_EVIDENCE_GROUPS = (
    ("保单", "保险合同", "条款"),
    ("驾驶人", "司机", "指定驾驶", "限定驾驶"),
)
REGION_SELECTION_EVIDENCE_GROUPS = (
    ("投保城市", "投保地区", "承保区域", "使用地", "登记地"),
    ("规则", "范围", "如实", "核验", "承保"),
)
POLICY_RELOCATION_EVIDENCE_GROUPS = (
    ("保单", "保险合同"),
    ("使用地", "常驻地", "异地", "迁移", "地址"),
    ("批改", "变更", "承保方", "保险公司", "条款"),
)
NON_LISTED_DRIVER_CLAIM_EVIDENCE_GROUPS = (
    ("保险责任", "赔偿", "赔付", "理赔"),
    ("驾驶人", "驾驶资格", "司机"),
    ("条款", "事故认定", "责任", "保单"),
)
POLICY_ENDORSEMENT_EVIDENCE_GROUPS = (
    ("保单", "保险合同", "批改"),
    ("驾驶人", "司机"),
    ("使用地", "常驻地", "异地", "城市"),
    ("用途", "使用性质", "营运", "非营运"),
)
GENERAL_INSURANCE_EVIDENCE_GROUPS = (
    ("车险", "保险", "交强险", "车损险", "三者险", "insurance", "coverage"),
)
_GENERAL_TOPIC_RULES = (
    (
        "policy_applicability",
        ("保单", "异地", "跨地区", "跨省", "承保地区", "使用地"),
        ("保单", "异地", "跨地区", "跨省", "承保地区", "使用地", "条款"),
    ),
    (
        "third_party_coverage",
        ("三者险", "第三者责任"),
        ("三者险", "第三者责任", "第三方人伤", "第三方财产"),
    ),
    ("vehicle_damage_coverage", ("车损险",), ("车损险", "本车损失", "车辆损失")),
    ("compulsory_coverage", ("交强险",), ("交强险", "强制保险")),
    (
        "coverage_plan",
        ("怎么买", "怎么选", "购买", "投保", "方案", "推荐", "配置", "保额", "coverage plan"),
        ("方案", "保障", "配置", "选择", "投保", "购买", "保额", "险种", "plan"),
    ),
    (
        "vehicle_energy",
        ("新能源", "电车", "纯电", "混动", "油车", "燃油车"),
        ("新能源", "电池", "电机", "电控", "纯电", "混动", "燃油车"),
    ),
    ("coverage_scope", ("保障范围", "保什么", "险种"), ("保障", "责任范围", "险种", "赔偿范围")),
)
CLAIMS_GENERAL_EVIDENCE_GROUPS = (
    ("保险事故", "理赔", "赔偿", "给付保险金", "保险责任"),
    ("损失", "核定", "证明", "资料", "报案", "申请"),
    ("保险人", "保险公司", "被保险人", "保险金", "保险合同"),
)
CLAIMS_LIABILITY_EVIDENCE_GROUPS = (
    ("交通事故", "赔偿", "保险责任"),
    ("责任", "认定", "过错", "免责", "赔偿"),
)
CLAIMS_LOSS_ASSESSMENT_EVIDENCE_GROUPS = (
    ("补充", "追加", "重新", "二次", "复勘", "隐蔽", "新发现", "暗伤", "核定"),
    ("定损", "核损", "损失", "维修", "拆解", "资料", "赔偿", "给付保险金"),
)
_LOSS_ASSESSMENT_STRONG_SIGNALS = (
    "补充定损", "追加定损", "重新定损", "二次定损", "补充核损", "重新核损", "二次核损",
    "复勘", "暗伤", "隐损", "隐蔽损失", "新发现损失",
)
_LOSS_ASSESSMENT_ACTIONS = ("定损", "核损")
_LOSS_ASSESSMENT_CONTEXT = ("事故", "理赔", "损失", "维修拆解", "拆解")
_CLAIMS_STRONG_SIGNALS = ("理赔", "报案", "保险事故", "赔付", "保险金")
_INSURANCE_CONTEXT = ("保险", "保单", "保险公司", "保险人", "被保险人", "车险", "交强险", "商业险")
_OUT_OF_SCOPE_TARGET_SIGNALS = (
    "工资", "薪资", "薪酬", "招聘", "招人", "应聘", "求职", "岗位", "职位",
    "考证", "培训", "职业", "定损员", "理赔员", "赔偿部门",
)
_CONTACT_TARGET_SIGNALS = ("电话", "热线", "联系方式", "客服电话", "联系号码")
_CONTACT_EVIDENCE_GROUP = ("电话", "热线", "联系方式", "客服电话", "联系号码")
_REPORT_TARGET_SIGNALS = ("报案",)
_REPORT_EVIDENCE_GROUP = ("报案", "及时通知保险人", "通知保险公司", "事故通知")
_CLAIM_APPLICATION_TARGET_SIGNALS = ("申请", "请求", "怎么办", "怎么理赔", "如何理赔", "流程", "材料", "资料", "办理")
_CLAIM_APPLICATION_ACTION_GROUP = ("申请", "请求")
_CLAIM_APPLICATION_PROCESS_GROUP = ("资料", "证明", "核定")
_CLAIM_DECISION_TARGET_SIGNALS = ("进度", "多久", "时限", "核定", "结果", "状态")
_CLAIM_DECISION_EVIDENCE_GROUP = ("核定", "通知", "结果", "时限")
_LIABILITY_SIGNALS = (
    "责任认定", "责任划分", "谁的责任", "全责", "主责", "次责", "免责", "赔多少",
)
_LIABILITY_CONTEXT_SIGNALS = ("交通事故", "车辆事故", "机动车事故", "碰撞", "追尾")
_LIABILITY_RELATION_SIGNALS = ("划分", "认定", "谁", "怎么", "如何", "全责", "主责", "次责", "免责")
_CLAIMS_EXPANSION_PREFIX = "车险理赔补充定损"
_CLAIMS_EXPANSION_SUFFIX = "补充提供损失程度证明资料；请保险人重新核定"


@dataclass(frozen=True)
class RetrievalProfile:
    """A reversible plan: generation uses original_query, retrieval uses retrieval_query."""

    original_query: str
    retrieval_query: str
    domain: str
    knowledge_types: tuple[str, ...]
    applied: bool
    reason_code: str
    focus_reason_code: str
    relevance_profile: str
    target: str
    required_evidence_groups: tuple[tuple[str, ...], ...]
    policy_version: str = RAG_QUERY_POLICY_VERSION
    relevance_policy_version: str = RAG_RELEVANCE_POLICY_VERSION


def build_retrieval_profile(user_input: str, *, max_chars: int = 500) -> RetrievalProfile:
    """Build a deterministic retrieval-only expansion without evaluation labels or ids."""
    original = str(user_input or "").strip()[:max_chars]
    normalized = unicodedata.normalize("NFKC", original)
    focused = focus_query(normalized, max_chars=max_chars)
    base_query = focused.focused or normalized
    policy_endorsement = (
        "保单" in normalized
        and any(signal in normalized for signal in ("司机", "驾驶人"))
        and any(signal in normalized for signal in ("调去", "使用地", "常驻地", "异地", "城市", "用途"))
        and any(signal in normalized for signal in ("改", "批改", "变更", "生效"))
    )
    if policy_endorsement:
        return RetrievalProfile(
            original_query=original,
            retrieval_query=f"车辆驾驶人、常驻使用地和用途变化的保单批改：{base_query}；生效时间；承保方确认"[:max_chars],
            domain="policy_endorsement",
            knowledge_types=(), applied=True,
            reason_code="policy_endorsement_clarification",
            focus_reason_code=focused.reason_code,
            relevance_profile=POLICY_ENDORSEMENT_PROFILE,
            target="policy_endorsement_clarification",
            required_evidence_groups=POLICY_ENDORSEMENT_EVIDENCE_GROUPS,
        )
    non_listed_driver_claim = (
        any(signal in normalized for signal in ("驾照", "驾驶资格"))
        and any(signal in normalized for signal in ("限定司机", "限定驾驶人", "指定司机", "指定驾驶人"))
        and any(signal in normalized for signal in ("没写", "未写", "没有", "不限定", "非限定"))
    )
    if non_listed_driver_claim:
        return RetrievalProfile(
            original_query=original,
            retrieval_query=f"非限定驾驶人车险赔付边界：{base_query}；驾驶资格；事故认定；保险条款"[:max_chars],
            domain="claims_driver_boundary",
            knowledge_types=CLAIMS_KNOWLEDGE_TYPES,
            applied=True,
            reason_code="non_listed_driver_claim_boundary",
            focus_reason_code=focused.reason_code,
            relevance_profile=NON_LISTED_DRIVER_CLAIM_PROFILE,
            target="non_listed_driver_claim",
            required_evidence_groups=NON_LISTED_DRIVER_CLAIM_EVIDENCE_GROUPS,
        )
    driver_arrangement = (
        "保单" in normalized
        and any(signal in normalized for signal in ("司机", "驾驶人"))
        and any(signal in normalized for signal in ("没写", "未写", "没有", "不限定", "非限定"))
    )
    if driver_arrangement:
        return RetrievalProfile(
            original_query=original,
            retrieval_query=f"保单驾驶人约定：{base_query}；指定驾驶人；限定驾驶人；实际驾驶频率"[:max_chars],
            domain="driver_arrangement",
            knowledge_types=(),
            applied=True,
            reason_code="driver_arrangement_boundary",
            focus_reason_code=focused.reason_code,
            relevance_profile=DRIVER_ARRANGEMENT_PROFILE,
            target="driver_arrangement",
            required_evidence_groups=DRIVER_ARRANGEMENT_EVIDENCE_GROUPS,
        )
    region_selection = (
        any(signal in normalized for signal in ("投保地区", "投保城市"))
        and any(signal in normalized for signal in ("填哪个", "选哪个", "怎么填", "怎么选"))
    )
    if region_selection:
        return RetrievalProfile(
            original_query=original,
            retrieval_query=f"登记地与长期使用地不同时的投保城市字段：{base_query}；字段定义；承保区域校验"[:max_chars],
            domain="region_selection",
            knowledge_types=(),
            applied=True,
            reason_code="region_selection_boundary",
            focus_reason_code=focused.reason_code,
            relevance_profile=REGION_SELECTION_PROFILE,
            target="underwriting_region_selection",
            required_evidence_groups=REGION_SELECTION_EVIDENCE_GROUPS,
        )
    policy_relocation = (
        "保单" in normalized
        and any(signal in normalized for signal in ("搬", "迁", "异地", "长期在", "一直在"))
        and any(signal in normalized for signal in ("改", "批改", "变更"))
    )
    if policy_relocation:
        return RetrievalProfile(
            original_query=original,
            retrieval_query=f"车辆常驻使用地变化与保单批改：{base_query}；保单条款；承保方确认"[:max_chars],
            domain="policy_relocation",
            knowledge_types=(),
            applied=True,
            reason_code="policy_relocation_boundary",
            focus_reason_code=focused.reason_code,
            relevance_profile=POLICY_RELOCATION_PROFILE,
            target="policy_relocation_change",
            required_evidence_groups=POLICY_RELOCATION_EVIDENCE_GROUPS,
        )
    if any(signal in normalized for signal in _OUT_OF_SCOPE_TARGET_SIGNALS):
        return RetrievalProfile(
            original_query=original,
            retrieval_query=base_query,
            domain="unmapped",
            knowledge_types=(),
            applied=focused.applied,
            reason_code="query_target_out_of_scope",
            focus_reason_code=focused.reason_code,
            relevance_profile="unmapped_insurance_topic_v1",
            target="out_of_scope",
            required_evidence_groups=(),
        )
    loss_assessment = (
        any(signal in normalized for signal in _LOSS_ASSESSMENT_STRONG_SIGNALS)
        or (
            any(action in normalized for action in _LOSS_ASSESSMENT_ACTIONS)
            and any(context in normalized for context in _LOSS_ASSESSMENT_CONTEXT)
        )
    )
    if loss_assessment:
        retrieval_query = (
            f"{_CLAIMS_EXPANSION_PREFIX}：{base_query}；{_CLAIMS_EXPANSION_SUFFIX}"
        )[:max_chars]
        return RetrievalProfile(
            original_query=original,
            retrieval_query=retrieval_query,
            domain="claims_loss_assessment",
            knowledge_types=CLAIMS_KNOWLEDGE_TYPES,
            applied=True,
            reason_code="claims_loss_assessment_query_expanded",
            focus_reason_code=focused.reason_code,
            relevance_profile=CLAIMS_LOSS_ASSESSMENT_PROFILE,
            target="loss_assessment",
            required_evidence_groups=CLAIMS_LOSS_ASSESSMENT_EVIDENCE_GROUPS,
        )
    liability_query = any(signal in normalized for signal in _LIABILITY_SIGNALS) or (
        any(signal in normalized for signal in _LIABILITY_CONTEXT_SIGNALS)
        and "责任" in normalized
        and any(signal in normalized for signal in _LIABILITY_RELATION_SIGNALS)
    )
    if liability_query:
        return RetrievalProfile(
            original_query=original,
            retrieval_query=f"道路交通事故责任与车险赔偿：{base_query}；事故责任认定；保险责任范围"[:max_chars],
            domain="claims_liability",
            knowledge_types=CLAIMS_KNOWLEDGE_TYPES,
            applied=True,
            reason_code="claims_liability_query_expanded",
            focus_reason_code=focused.reason_code,
            relevance_profile=CLAIMS_LIABILITY_PROFILE,
            target="liability_determination",
            required_evidence_groups=CLAIMS_LIABILITY_EVIDENCE_GROUPS,
        )
    claims_general = (
        any(signal in normalized for signal in _CLAIMS_STRONG_SIGNALS)
        or (
            any(context in normalized for context in _INSURANCE_CONTEXT)
            and any(signal in normalized for signal in ("赔偿", "补充材料", "赔款"))
        )
    )
    if claims_general:
        if any(signal in normalized for signal in _CONTACT_TARGET_SIGNALS):
            target = "claim_contact"
            target_groups = (_CONTACT_EVIDENCE_GROUP,)
            retrieval_prefix = "车险报案联系方式"
            retrieval_suffix = "报案电话；客服热线；联系方式"
        elif any(signal in normalized for signal in _REPORT_TARGET_SIGNALS):
            target = "claim_report_process"
            target_groups = (_REPORT_EVIDENCE_GROUP,)
            retrieval_prefix = "车险报案流程"
            retrieval_suffix = "保险事故后及时通知保险人；报案处理要求"
        elif any(signal in normalized for signal in _CLAIM_APPLICATION_TARGET_SIGNALS):
            target = "claim_application"
            target_groups = (_CLAIM_APPLICATION_ACTION_GROUP, _CLAIM_APPLICATION_PROCESS_GROUP)
            retrieval_prefix = "车险理赔申请"
            retrieval_suffix = "赔偿请求；证明资料；保险人核定"
        elif any(signal in normalized for signal in _CLAIM_DECISION_TARGET_SIGNALS):
            target = "claim_decision"
            target_groups = (_CLAIM_DECISION_EVIDENCE_GROUP,)
            retrieval_prefix = "车险理赔核定"
            retrieval_suffix = "核定进度；结果通知；处理时限"
        else:
            return RetrievalProfile(
                original_query=original,
                retrieval_query=base_query,
                domain="unmapped",
                knowledge_types=(),
                applied=focused.applied,
                reason_code="query_target_unmapped",
                focus_reason_code=focused.reason_code,
                relevance_profile="unmapped_insurance_topic_v1",
                target="unknown",
                required_evidence_groups=(),
            )
        return RetrievalProfile(
            original_query=original,
            retrieval_query=f"{retrieval_prefix}：{base_query}；{retrieval_suffix}"[:max_chars],
            domain="claims_general",
            knowledge_types=CLAIMS_KNOWLEDGE_TYPES,
            applied=True,
            reason_code=f"{target}_query_expanded",
            focus_reason_code=focused.reason_code,
            relevance_profile=CLAIMS_GENERAL_PROFILE,
            target=target,
            required_evidence_groups=(*CLAIMS_GENERAL_EVIDENCE_GROUPS, *target_groups),
        )
    topic_match = next(
        ((target, evidence) for target, signals, evidence in _GENERAL_TOPIC_RULES if any(signal in normalized for signal in signals)),
        None,
    )
    if topic_match is None:
        return RetrievalProfile(
            original_query=original,
            retrieval_query=base_query,
            domain="unmapped",
            knowledge_types=(),
            applied=focused.applied,
            reason_code="query_topic_unmapped",
            focus_reason_code=focused.reason_code,
            relevance_profile="unmapped_insurance_topic_v1",
            target="unknown",
            required_evidence_groups=(),
        )
    target, topic_group = topic_match
    return RetrievalProfile(
        original_query=original,
        retrieval_query=base_query,
        domain="general",
        knowledge_types=(),
        applied=focused.applied,
        reason_code="explicit_focus_applied" if focused.applied else "query_unchanged",
        focus_reason_code=focused.reason_code,
        relevance_profile=GENERAL_INSURANCE_PROFILE,
        target=target,
        required_evidence_groups=(*GENERAL_INSURANCE_EVIDENCE_GROUPS, topic_group),
    )


def is_boundary_continuation(user_input: str, prior_profile: str) -> bool:
    """Recognize only narrow follow-ups for an immediately established boundary topic."""
    text = unicodedata.normalize("NFKC", str(user_input or ""))
    signals = {
        REGION_SELECTION_PROFILE: ("城市", "投保地区", "投保城市", "系统只让", "只能选"),
        POLICY_RELOCATION_PROFILE: ("牌照", "不迁", "使用地", "常驻", "一直在", "长期在"),
        POLICY_ENDORSEMENT_PROFILE: ("用途", "司机", "驾驶人", "使用地", "常驻地", "没变", "不变"),
        DRIVER_ARRANGEMENT_PROFILE: ("驾驶频率", "一个月", "偶尔", "经常开"),
    }
    return prior_profile in signals and any(signal in text for signal in signals[prior_profile])


def build_contextual_retrieval_profile(
    user_input: str, prior_profile: str = "", *, max_chars: int = 500,
) -> RetrievalProfile:
    """Carry one narrow server-owned topic across anaphoric follow-up turns."""
    direct = build_retrieval_profile(user_input, max_chars=max_chars)
    if direct.relevance_profile in DETERMINISTIC_BOUNDARY_PROFILES:
        return direct
    if not is_boundary_continuation(user_input, prior_profile):
        return direct
    configs = {
        REGION_SELECTION_PROFILE: (
            "region_selection", "context_region_selection_boundary",
            "underwriting_region_selection", REGION_SELECTION_EVIDENCE_GROUPS, (),
        ),
        POLICY_RELOCATION_PROFILE: (
            "policy_relocation", "context_policy_relocation_boundary",
            "policy_relocation_change", POLICY_RELOCATION_EVIDENCE_GROUPS, (),
        ),
        POLICY_ENDORSEMENT_PROFILE: (
            "policy_endorsement", "context_policy_endorsement_clarification",
            "policy_endorsement_clarification", POLICY_ENDORSEMENT_EVIDENCE_GROUPS, (),
        ),
        DRIVER_ARRANGEMENT_PROFILE: (
            "driver_arrangement", "context_driver_arrangement_boundary",
            "driver_arrangement", DRIVER_ARRANGEMENT_EVIDENCE_GROUPS, (),
        ),
    }
    domain, reason, target, groups, knowledge_types = configs[prior_profile]
    original = str(user_input or "").strip()[:max_chars]
    return RetrievalProfile(
        original_query=original,
        retrieval_query=f"延续上一轮已确认的车险主题：{original}"[:max_chars],
        domain=domain, knowledge_types=knowledge_types, applied=True,
        reason_code=reason, focus_reason_code=direct.focus_reason_code,
        relevance_profile=prior_profile, target=target, required_evidence_groups=groups,
    )
