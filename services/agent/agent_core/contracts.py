"""Version 2 invocation, retrieval and answer contracts.

These objects are deliberately small, immutable-at-the-boundary records.  They
are the only data types allowed to cross the consultation/RAG boundary.  In
particular, a model can suggest a query, but it can never create the tenant or
subject filters carried by :class:`InvocationEnvelope`.
"""

from __future__ import annotations

import hashlib
import hmac
import math
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any, Callable, Mapping
from types import MappingProxyType
from time import perf_counter


SCHEMA_VERSION = "agent_schema_v2"
_SAFE_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")


class RetrievalStatus(StrEnum):
    PASSED = "passed"
    DEGRADED = "degraded"
    NO_EVIDENCE = "no_evidence"
    UNAVAILABLE = "retrieval_unavailable"


class ResultStatus(StrEnum):
    ANSWERED = "answered"
    CLARIFY = "clarify"
    NO_EVIDENCE = "no_evidence"
    UNAVAILABLE = "retrieval_unavailable"
    HUMAN_REVIEW = "pending_human_review"
    SAFE_FALLBACK = "safe_fallback"


@dataclass(frozen=True, slots=True)
class GateOutcome:
    status: str
    reason_code: str
    details: Mapping[str, Any] = field(default_factory=dict)
    rejected_reason_counts: Mapping[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "reason_code": self.reason_code,
            "details": dict(self.details),
            "rejected_reason_counts": dict(self.rejected_reason_counts),
        }


def _required_id(value: str, name: str) -> str:
    value = str(value or "").strip()
    if not value or not _SAFE_ID.fullmatch(value):
        raise ValueError(f"{name}_invalid")
    return value


@dataclass(frozen=True, slots=True)
class InvocationEnvelope:
    request_id: str
    trace_id: str
    session_id: str
    subject_id: str
    tenant_id: str
    authn_level: str
    scopes: frozenset[str] = field(default_factory=frozenset)
    carrier: str = ""
    vehicle_ref: str = ""
    consent_version: str = ""
    trust_source: str = "gateway"
    schema_version: str = SCHEMA_VERSION

    def __post_init__(self) -> None:
        for name in ("request_id", "trace_id", "session_id", "subject_id", "tenant_id"):
            _required_id(getattr(self, name), name)
        if self.schema_version != SCHEMA_VERSION:
            raise ValueError("state_schema_mismatch")
        if self.authn_level not in {"authenticated", "service", "anonymous"}:
            raise ValueError("authn_level_invalid")
        if self.authn_level != "anonymous" and not self.subject_id:
            raise ValueError("subject_required")
        if self.authn_level == "anonymous" and self.scopes:
            raise ValueError("anonymous_scopes_forbidden")
        if self.trust_source not in {"gateway", "local", "test"}:
            raise ValueError("trust_source_invalid")

    @classmethod
    def trusted(
        cls,
        *,
        session_id: str,
        subject_id: str,
        tenant_id: str,
        request_id: str | None = None,
        trace_id: str | None = None,
        authn_level: str = "authenticated",
        scopes: frozenset[str] = frozenset({"vehicle:write", "quote:write", "policy:read", "ocr:write", "order:write"}),
        carrier: str = "",
        vehicle_ref: str = "",
        consent_version: str = "",
        trust_source: str = "local",
    ) -> "InvocationEnvelope":
        return cls(
            request_id=request_id or uuid.uuid4().hex,
            trace_id=trace_id or uuid.uuid4().hex,
            session_id=session_id,
            subject_id=subject_id,
            tenant_id=tenant_id,
            authn_level=authn_level,
            scopes=scopes,
            carrier=carrier,
            vehicle_ref=vehicle_ref,
            consent_version=consent_version,
            trust_source=trust_source,
        )

    @classmethod
    def from_gateway(
        cls,
        claims: Mapping[str, Any],
        signature: str,
        secret: str,
        *,
        replay_guard: Callable[[str], bool],
        now_epoch: int | None = None,
    ) -> "InvocationEnvelope":
        payload = repr(sorted((str(k), str(v)) for k, v in claims.items())).encode("utf-8")
        expected = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
        if not secret or not hmac.compare_digest(expected, str(signature or "")):
            raise ValueError("gateway_signature_invalid")
        try:
            issued_at = int(claims.get("issued_at"))
            expires_at = int(claims.get("expires_at"))
        except (TypeError, ValueError) as exc:
            raise ValueError("gateway_time_claim_invalid") from exc
        now = int(datetime.now(timezone.utc).timestamp()) if now_epoch is None else int(now_epoch)
        if issued_at > now + 30 or expires_at < now or expires_at <= issued_at or expires_at - issued_at > 300:
            raise ValueError("gateway_time_claim_invalid")
        nonce = _required_id(str(claims.get("nonce") or ""), "gateway_nonce")
        try:
            accepted = bool(replay_guard(nonce))
        except Exception as exc:
            raise ValueError("gateway_replay_guard_unavailable") from exc
        if not accepted:
            raise ValueError("gateway_replay_detected")
        return cls(
            request_id=str(claims.get("request_id") or ""), trace_id=str(claims.get("trace_id") or ""),
            session_id=str(claims.get("session_id") or ""), subject_id=str(claims.get("subject_id") or ""),
            tenant_id=str(claims.get("tenant_id") or ""), authn_level=str(claims.get("authn_level") or "authenticated"),
            scopes=frozenset(str(v) for v in claims.get("scopes", ())), carrier=str(claims.get("carrier") or ""),
            vehicle_ref=str(claims.get("vehicle_ref") or ""), consent_version=str(claims.get("consent_version") or ""),
            trust_source="gateway",
        )

    def public_metadata(self) -> dict[str, str]:
        return {
            "schema_version": self.schema_version,
            "request_id": self.request_id,
            "trace_id": self.trace_id,
            "session_id": self.session_id,
            "subject_id_hash": digest(self.subject_id),
            "tenant_id_hash": digest(self.tenant_id),
            "authn_level": self.authn_level,
        }


@dataclass(frozen=True, slots=True)
class DecisionContext:
    envelope: InvocationEnvelope
    intent_name: str = ""
    protocol: str = ""
    state_revision: int = 0
    knowledge_boundary: str = ""
    trusted_filters: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RetrievalRequest:
    request_id: str
    trace_id: str
    original_query_ref: str
    semantic_query: str
    lexical_query: str
    business_type: str
    tenant_id: str
    subject_id: str
    hard_filters: Mapping[str, str | tuple[str, ...]] = field(default_factory=dict)
    knowledge_types: tuple[str, ...] = ()
    corpus_version: str = ""
    manifest_version: str = ""
    deadline_ms: int = 1800
    deadline_at_monotonic: float = 0.0
    attempt: int = 1
    subquery_id: str = "q0"
    fingerprint: str = ""

    def __post_init__(self) -> None:
        if not self.original_query_ref.strip() or not self.semantic_query.strip() or not self.lexical_query.strip():
            raise ValueError("retrieval_query_empty")
        _required_id(self.request_id, "request_id")
        _required_id(self.trace_id, "trace_id")
        if not self.tenant_id or not self.subject_id:
            raise ValueError("retrieval_identity_missing")
        filters = dict(self.hard_filters)
        if (
            filters.get("tenant_id") != self.tenant_id
            or filters.get("subject_id") != self.subject_id
            or filters.get("business_type") != self.business_type
        ):
            raise ValueError("retrieval_hard_filter_mismatch")
        object.__setattr__(self, "hard_filters", MappingProxyType(filters))
        if self.attempt < 1 or self.attempt > 2:
            raise ValueError("retrieval_attempt_invalid")
        if not re.fullmatch(r"q[0-2]", self.subquery_id):
            raise ValueError("retrieval_subquery_invalid")
        if self.deadline_ms < 1:
            raise ValueError("retrieval_deadline_invalid")
        if not self.deadline_at_monotonic:
            object.__setattr__(self, "deadline_at_monotonic", perf_counter() + self.deadline_ms / 1000)
        elif not math.isfinite(float(self.deadline_at_monotonic)):
            raise ValueError("retrieval_deadline_invalid")
        if not self.corpus_version.strip() or not self.manifest_version.strip():
            raise ValueError("retrieval_corpus_version_missing")
        if not self.fingerprint:
            object.__setattr__(self, "fingerprint", digest(
                "|".join((
                    self.original_query_ref, self.semantic_query, self.lexical_query, self.subquery_id,
                    self.business_type, ",".join(self.knowledge_types), self.corpus_version,
                    self.manifest_version, repr(sorted(self.hard_filters.items())),
                ))
            ))


@dataclass(frozen=True, slots=True)
class SubQueryPlan:
    plan_id: str
    requests: tuple[RetrievalRequest, ...]
    max_subqueries: int = 3

    def __post_init__(self) -> None:
        if not self.plan_id or not 1 <= len(self.requests) <= self.max_subqueries <= 3:
            raise ValueError("subquery_plan_invalid")
        root = self.requests[0]
        for request in self.requests:
            if (
                request.request_id != root.request_id
                or request.trace_id != root.trace_id
                or request.hard_filters != root.hard_filters
                or request.corpus_version != root.corpus_version
                or request.manifest_version != root.manifest_version
                or request.attempt != root.attempt
            ):
                raise ValueError("subquery_scope_changed")
        if len({request.subquery_id for request in self.requests}) != len(self.requests):
            raise ValueError("subquery_id_duplicate")


@dataclass(frozen=True, slots=True)
class CitationAnchor:
    evidence_id: str
    source_path: str
    chunk_id: str
    chunk_index: int | None
    anchor_ref: str = ""
    exact_spans: tuple[tuple[int, int], ...] = ()
    context_refs: tuple[str, ...] = ()
    corpus_version: str = ""
    manifest_version: str = ""
    score: float = 0.0
    score_rounded: float | None = None
    rank: int = 0

    def __post_init__(self) -> None:
        source = str(self.source_path or "")
        if not source or source.startswith(("/", "\\")) or "://" in source or re.match(r"^[A-Za-z]:[\\/]", source):
            raise ValueError("citation_source_path_invalid")
        if "\x00" in source or "\\" in source or any(part == ".." for part in re.split(r"[/\\]", source)):
            raise ValueError("citation_source_path_invalid")
        if not self.chunk_id or not isinstance(self.chunk_index, int) or self.chunk_index < 0:
            raise ValueError("citation_chunk_invalid")
        try:
            score = float(self.score)
        except (TypeError, ValueError) as exc:
            raise ValueError("citation_score_invalid") from exc
        if not math.isfinite(score):
            raise ValueError("citation_score_invalid")
        object.__setattr__(self, "score", score)
        object.__setattr__(self, "score_rounded", round(score, 6) if self.score_rounded is None else float(self.score_rounded))
        if self.score_rounded != round(score, 6) or self.rank < 0:
            raise ValueError("citation_score_invalid")
        for start, end in self.exact_spans:
            if not isinstance(start, int) or not isinstance(end, int) or start < 0 or end < start:
                raise ValueError("citation_span_invalid")


@dataclass(frozen=True, slots=True)
class VerifiedEvidenceBundle:
    request_id: str
    status: RetrievalStatus
    evidence: tuple[Mapping[str, Any], ...] = ()
    citations: tuple[CitationAnchor, ...] = ()
    reason_code: str = ""
    attempt: int = 1
    fingerprint: str = ""

    def __post_init__(self) -> None:
        if self.status == RetrievalStatus.PASSED and not self.citations:
            raise ValueError("passed_bundle_requires_citations")
        if self.attempt > 2:
            raise ValueError("retrieval_attempt_invalid")


@dataclass(frozen=True, slots=True)
class SufficiencyResult:
    status: RetrievalStatus
    reason_code: str
    covered_groups: tuple[str, ...] = ()
    missing_groups: tuple[str, ...] = ()
    retry_allowed: bool = False


@dataclass(frozen=True, slots=True)
class RiskRoute:
    level: str
    status: ResultStatus
    reason_code: str
    human_review_required: bool = False


@dataclass(frozen=True, slots=True)
class ConsultationResult:
    status: ResultStatus
    answer: str
    citations: tuple[CitationAnchor, ...] = ()
    risk_route: RiskRoute = field(default_factory=lambda: RiskRoute("low", ResultStatus.ANSWERED, "answered"))
    request_id: str = ""
    trace_id: str = ""
    reason_code: str = ""
    schema_version: str = SCHEMA_VERSION


def digest(value: Any) -> str:
    return hashlib.sha256(str(value).encode("utf-8", "ignore")).hexdigest()[:24]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()
