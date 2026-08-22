"""A1 consultation boundary: rewrite, validation and DLP."""

from __future__ import annotations

import os
import re
from time import perf_counter
from dataclasses import dataclass
from typing import Iterable

from .contracts import DecisionContext, InvocationEnvelope, RetrievalRequest, digest


_PII = re.compile(
    r"(?:(?<!\d)\d{17}[0-9X](?![A-Z0-9])|(?<!\d)\d{15}(?!\d)|"
    r"(?<![A-Z0-9])[A-HJ-NPR-Z0-9]{17}(?![A-Z0-9])|1[3-9]\d{9}|"
    r"[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼][A-Z][A-Z0-9]{5,6}|"
    r"(?<![A-Z0-9])[A-Z]{1,3}-[A-Z][A-Z0-9]{5,6}(?![A-Z0-9])|"
    r"[\u4e00-\u9fa5]{2,4}(?:先生|女士))",
    re.I,
)
_FILTER_WORDS = frozenset({"tenant", "tenant_id", "subject", "subject_id", "carrier", "vehicle", "corpus", "knowledge_version"})


def redact(value: str) -> str:
    # The marker intentionally contains no ASCII plate/VIN-like sequence, so
    # the post-rewrite DLP validator cannot mistake its own redaction token for PII.
    return _PII.sub("[已移除]", str(value or ""))


@dataclass(frozen=True)
class RewriteResult:
    original_query: str
    semantic_query: str
    lexical_query: str
    reason_code: str = "query_rewritten"


class DecisionContextAssembler:
    """Build server-owned context; no user/model value becomes a hard filter."""

    def __call__(self, envelope: InvocationEnvelope, *, state_revision: int = 0, intent_name: str = "", boundary: str = "") -> DecisionContext:
        filters: dict[str, str] = {"tenant_id": envelope.tenant_id, "subject_id": envelope.subject_id}
        if envelope.carrier:
            filters["carrier"] = envelope.carrier
        if envelope.vehicle_ref:
            filters["vehicle_ref"] = envelope.vehicle_ref
        return DecisionContext(
            envelope=envelope, intent_name=intent_name, protocol="consultation", state_revision=state_revision,
            knowledge_boundary=boundary, trusted_filters=filters,
        )


class QueryRewriter:
    def rewrite(self, original_query: str, *, context: DecisionContext) -> RewriteResult:
        original = str(original_query or "").strip()
        if not original:
            raise ValueError("query_empty")
        safe = redact(original)
        # Keep lexical form close to the user wording; semantic form adds only
        # server-owned domain context and never identity/filter instructions.
        semantic = safe
        if context.knowledge_boundary:
            semantic = f"{safe} 车险知识边界:{context.knowledge_boundary}"
        lexical = re.sub(r"[\s\u3000]+", " ", safe).strip()
        return RewriteResult(original, semantic[:1000], lexical[:1000])


class RewriteValidator:
    def validate(self, rewrite: RewriteResult, *, context: DecisionContext) -> None:
        if not rewrite.original_query or not rewrite.semantic_query or not rewrite.lexical_query:
            raise ValueError("rewrite_empty")
        if _PII.search(rewrite.semantic_query) or _PII.search(rewrite.lexical_query):
            raise ValueError("rewrite_contains_pii")
        lowered = f"{rewrite.semantic_query} {rewrite.lexical_query}".lower()
        if any(word in lowered for word in _FILTER_WORDS):
            # Domain words do not grant permission to manufacture identity or
            # scope clauses. Every hard filter remains server-owned.
            raise ValueError("rewrite_filter_injection")
        for key, value in context.trusted_filters.items():
            if not value:
                raise ValueError(f"trusted_filter_empty:{key}")


def build_retrieval_request(
    envelope: InvocationEnvelope,
    rewrite: RewriteResult,
    *,
    context: DecisionContext,
    business_type: str = "quote",
    knowledge_types: Iterable[str] = (),
    corpus_version: str = "",
    manifest_version: str = "",
    attempt: int = 1,
    deadline_ms: int | None = None,
) -> RetrievalRequest:
    RewriteValidator().validate(rewrite, context=context)
    try:
        resolved_deadline_ms = int(
            os.getenv("RAG_RETRIEVAL_DEADLINE_MS", "1800")
            if deadline_ms is None else deadline_ms
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("retrieval_deadline_invalid") from exc
    if resolved_deadline_ms <= 0:
        raise ValueError("retrieval_deadline_invalid")
    deadline_at_monotonic = perf_counter() + resolved_deadline_ms / 1000
    filters = dict(context.trusted_filters)
    filters["business_type"] = business_type
    # Document approval is a server policy. User input and model rewrites never
    # get an opportunity to widen this filter to draft or unapproved material.
    filters["status"] = "effective"
    return RetrievalRequest(
        request_id=envelope.request_id,
        trace_id=envelope.trace_id,
        original_query_ref=digest(rewrite.original_query),
        semantic_query=rewrite.semantic_query,
        lexical_query=rewrite.lexical_query,
        business_type=business_type,
        tenant_id=envelope.tenant_id,
        subject_id=envelope.subject_id,
        hard_filters=filters,
        knowledge_types=tuple(dict.fromkeys(str(v) for v in knowledge_types if v)),
        corpus_version=corpus_version,
        manifest_version=manifest_version,
        attempt=attempt,
        deadline_ms=resolved_deadline_ms,
        deadline_at_monotonic=deadline_at_monotonic,
    )
