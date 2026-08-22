"""A3 output gates for grounded consultation results."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping, Protocol, Sequence

from .contracts import ConsultationResult, ResultStatus, RetrievalStatus, RiskRoute, VerifiedEvidenceBundle, digest


class ClaimEntailmentPort(Protocol):
    def verify(self, claims: Sequence[str], evidence: Sequence[Mapping[str, Any]]) -> bool: ...


class PromptRegistryPort(Protocol):
    def resolve(self, name: str) -> tuple[str, str]: ...


class HumanReviewPort(Protocol):
    def enqueue(self, *, request_id: str, reason_code: str, payload: Mapping[str, Any]) -> str: ...


@dataclass(frozen=True)
class GroundingDecision:
    allowed: bool
    reason_code: str
    status: ResultStatus
    entailment_reason_code: str = ""
    entailment_independence: str = ""


_ABSOLUTE = re.compile(r"(?:一定赔|保证承保|保证通过|100%通过|最便宜|必赔)")
_PII = re.compile(
    r"(?:(?<!\d)\d{17}[0-9X](?![A-Z0-9])|(?<!\d)\d{15}(?!\d)|"
    r"(?<![A-Z0-9])[A-HJ-NPR-Z0-9]{17}(?![A-Z0-9])|1[3-9]\d{9}|"
    r"[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼][A-Z][A-Z0-9]{5,6}|"
    r"(?<![A-Z0-9])[A-Z]{1,3}-[A-Z][A-Z0-9]{5,6}(?![A-Z0-9]))",
    re.I,
)


class FailClosedClaimEntailment:
    def verify(self, claims: Sequence[str], evidence: Sequence[Mapping[str, Any]]) -> bool:
        return False


def validate_consultation_draft(
    *,
    answer: str,
    citation_ids: Sequence[str],
    bundle: VerifiedEvidenceBundle,
    entailment: ClaimEntailmentPort | None,
    high_risk: bool = False,
    human_review: HumanReviewPort | None = None,
    request_id: str = "",
    review_context: Mapping[str, Any] | None = None,
) -> GroundingDecision:
    if bundle.status == RetrievalStatus.UNAVAILABLE:
        return GroundingDecision(False, "retrieval_unavailable", ResultStatus.UNAVAILABLE)
    if bundle.status == RetrievalStatus.NO_EVIDENCE:
        return GroundingDecision(False, "no_evidence", ResultStatus.NO_EVIDENCE)
    if bundle.status == RetrievalStatus.DEGRADED:
        return GroundingDecision(False, "evidence_insufficient", ResultStatus.NO_EVIDENCE)
    if bundle.status != RetrievalStatus.PASSED or not bundle.citations:
        return GroundingDecision(False, "evidence_not_verified", ResultStatus.NO_EVIDENCE)
    if not answer or _PII.search(answer):
        return GroundingDecision(False, "output_dlp_blocked", ResultStatus.SAFE_FALLBACK)
    if _ABSOLUTE.search(answer):
        return GroundingDecision(False, "absolute_claim_blocked", ResultStatus.SAFE_FALLBACK)
    known = {anchor.evidence_id for anchor in bundle.citations} | {anchor.chunk_id for anchor in bundle.citations}
    if not citation_ids or any(str(value) not in known for value in citation_ids):
        return GroundingDecision(False, "citation_closure_failed", ResultStatus.NO_EVIDENCE)
    claims = tuple(part.strip() for part in re.split(r"[。！？!?；;]+", answer) if part.strip())
    entailment_reason = "claim_entailment_unavailable"
    entailment_independence = "missing"
    try:
        if entailment is not None and hasattr(entailment, "verify_claims"):
            decision = entailment.verify_claims(claims, bundle.evidence)
            entailed = bool(getattr(decision, "entailed", False))
            entailment_reason = str(getattr(decision, "reason_code", "") or ("claims_entailed" if entailed else "claim_not_entailed"))
            entailment_independence = str(getattr(decision, "independence", "") or "unknown")
        else:
            entailed = entailment is not None and bool(entailment.verify(claims, bundle.evidence))
            entailment_reason = "claims_entailed" if entailed else "claim_entailment_unavailable"
            entailment_independence = "legacy_bool" if entailment is not None else "missing"
    except Exception:
        entailed = False
        entailment_reason = "claim_entailment_unavailable"
    if not entailed:
        if high_risk and human_review is not None:
            context = dict(review_context or {})
            payload: dict[str, Any] = {
                "answer_hash": digest(answer),
                "evidence_ids": [a.evidence_id for a in bundle.citations],
            }
            if context.get("tenant_id"):
                payload["tenant_id_hash"] = digest(context["tenant_id"])
            if context.get("subject_id"):
                payload["subject_id_hash"] = digest(context["subject_id"])
            other_hashes = {
                str(key): digest(value)
                for key, value in context.items()
                if key not in {"tenant_id", "subject_id"} and value not in (None, "")
            }
            if other_hashes:
                payload["review_context_hashes"] = other_hashes
            try:
                queue_id = str(human_review.enqueue(
                    request_id=request_id,
                    reason_code=entailment_reason,
                    payload=payload,
                ))
            except Exception:
                queue_id = ""
            if queue_id and re.fullmatch(r"[A-Za-z0-9_.:-]{8,128}", queue_id):
                return GroundingDecision(False, "human_review_enqueued", ResultStatus.HUMAN_REVIEW, entailment_reason, entailment_independence)
        return GroundingDecision(False, entailment_reason, ResultStatus.SAFE_FALLBACK, entailment_reason, entailment_independence)
    return GroundingDecision(True, "grounded_answer_verified", ResultStatus.ANSWERED, entailment_reason, entailment_independence)


def result_from_decision(*, decision: GroundingDecision, answer: str, bundle: VerifiedEvidenceBundle, request_id: str, trace_id: str) -> ConsultationResult:
    route = RiskRoute("high" if decision.status == ResultStatus.HUMAN_REVIEW else "low", decision.status, decision.reason_code, decision.status == ResultStatus.HUMAN_REVIEW)
    citations = bundle.citations if decision.allowed else ()
    if decision.allowed:
        rendered = answer
    elif decision.status == ResultStatus.HUMAN_REVIEW:
        rendered = "该问题需要人工复核，已进入审核队列；审核完成前不提供结论。"
    elif decision.status == ResultStatus.UNAVAILABLE:
        rendered = "知识检索服务暂时不可用，请稍后重试；本次不会把技术故障解释为没有相关资料。"
    elif decision.status == ResultStatus.NO_EVIDENCE:
        rendered = "当前知识库没有足够且可验证的材料支持结论，请补充承保公司、地区或具体场景。"
    else:
        rendered = "当前回答未通过安全或证据校验，已停止输出；请补充问题或转人工核实。"
    return ConsultationResult(decision.status, rendered, citations, route, request_id, trace_id, decision.reason_code)
