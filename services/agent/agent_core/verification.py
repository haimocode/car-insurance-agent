"""Stable verification contracts for retrieval evidence and answer citations."""

from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass, field
from pathlib import PurePosixPath
from typing import Any, Iterable

from services.rag.query_plan import (
    CLAIMS_GENERAL_PROFILE,
    CLAIMS_GENERAL_EVIDENCE_GROUPS,
    CLAIMS_LIABILITY_PROFILE,
    CLAIMS_LIABILITY_EVIDENCE_GROUPS,
    CLAIMS_LOSS_ASSESSMENT_PROFILE,
    CLAIMS_LOSS_ASSESSMENT_EVIDENCE_GROUPS,
    DRIVER_ARRANGEMENT_EVIDENCE_GROUPS,
    DRIVER_ARRANGEMENT_PROFILE,
    GENERAL_INSURANCE_EVIDENCE_GROUPS,
    GENERAL_INSURANCE_PROFILE,
    NON_LISTED_DRIVER_CLAIM_EVIDENCE_GROUPS,
    NON_LISTED_DRIVER_CLAIM_PROFILE,
    POLICY_RELOCATION_EVIDENCE_GROUPS,
    POLICY_RELOCATION_PROFILE,
    POLICY_ENDORSEMENT_EVIDENCE_GROUPS,
    POLICY_ENDORSEMENT_PROFILE,
    REGION_SELECTION_EVIDENCE_GROUPS,
    REGION_SELECTION_PROFILE,
)


VERIFICATION_STATUSES = frozenset({"passed", "degraded", "failed", "skipped"})
SAFE_VERIFICATION_DETAIL_KEYS = frozenset({
    "returned", "accepted", "rejected", "requested", "citation_required", "error_type",
})
SAFE_REJECTED_REASON_KEYS = frozenset({"structure", "knowledge_type", "profile", "evidence_group"})
SAFE_METADATA_KEYS = frozenset({
    "section", "category", "knowledge_type", "business_type", "carrier",
    "scenario", "source", "field_name", "priority", "effective_from",
    "related_tool", "risk_code", "kind_code", "normalized_failure_code",
})
MAX_SOURCE_PATH_LENGTH = 512
MAX_CHUNK_ID_LENGTH = 256
MAX_METADATA_ITEMS = 14
MAX_METADATA_KEY_LENGTH = 64
MAX_METADATA_VALUE_LENGTH = 200
_DRIVE_PATH = re.compile(r"^[A-Za-z]:")
_URL_PATH = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def _finite_score(value: Any) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("score_not_numeric")
    try:
        score = float(value)
    except (TypeError, ValueError):
        raise ValueError("score_not_numeric") from None
    if not math.isfinite(score):
        raise ValueError("score_not_finite")
    return round(score, 6)


def _source_path(value: Any) -> str:
    path = str(value or "").strip()
    if not path or len(path) > MAX_SOURCE_PATH_LENGTH:
        raise ValueError("source_path_length")
    if "\x00" in path or "\\" in path:
        raise ValueError("source_path_unsafe")
    if path.startswith(("/", "//")) or _DRIVE_PATH.match(path) or _URL_PATH.match(path):
        raise ValueError("source_path_absolute")
    raw_parts = path.split("/")
    if not raw_parts or any(part in {"", ".", ".."} for part in raw_parts):
        raise ValueError("source_path_traversal")
    parts = PurePosixPath(path).parts
    return "/".join(parts)


def _bounded_index(value: Any, *, one_based: bool) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("index_invalid")
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str) and value.isdigit():
        parsed = int(value)
    else:
        raise ValueError("index_invalid") from None
    minimum = 1 if one_based else 0
    if parsed < minimum or parsed > 10_000_000:
        raise ValueError("index_out_of_range")
    return parsed


def _safe_metadata(value: Any) -> dict[str, str | int | float | bool | None]:
    if not isinstance(value, dict):
        return {}
    result: dict[str, str | int | float | bool | None] = {}
    for raw_key, raw_value in value.items():
        if len(result) >= MAX_METADATA_ITEMS:
            break
        key = str(raw_key)
        if key not in SAFE_METADATA_KEYS or len(key) > MAX_METADATA_KEY_LENGTH:
            continue
        if raw_value is None or isinstance(raw_value, (str, bool)):
            clean: str | int | float | bool | None = raw_value
        elif isinstance(raw_value, int):
            if abs(raw_value) > 1_000_000_000_000:
                continue
            clean = raw_value
        elif isinstance(raw_value, float):
            if not math.isfinite(raw_value):
                continue
            clean = round(raw_value, 6)
        else:
            continue
        if isinstance(clean, str):
            clean = clean[:MAX_METADATA_VALUE_LENGTH]
        result[key] = clean
    return result


@dataclass(frozen=True)
class EvidenceRef:
    """Trace-safe, server-authored reference. It deliberately carries no chunk text."""

    source_path: str
    chunk_id: str
    chunk_index: int | None = None
    rank: int | None = None
    score: float | None = None
    rerank_score: float | None = None
    metadata: dict[str, str | int | float | bool | None] = field(default_factory=dict)
    schema_version: int = 1

    def __post_init__(self) -> None:
        object.__setattr__(self, "source_path", _source_path(self.source_path))
        chunk_id = str(self.chunk_id or "").strip()
        if not chunk_id or len(chunk_id) > MAX_CHUNK_ID_LENGTH or "\x00" in chunk_id:
            raise ValueError("chunk_id_invalid")
        object.__setattr__(self, "chunk_id", chunk_id)
        object.__setattr__(self, "chunk_index", _bounded_index(self.chunk_index, one_based=False))
        object.__setattr__(self, "rank", _bounded_index(self.rank, one_based=True))
        object.__setattr__(self, "score", _finite_score(self.score))
        object.__setattr__(self, "rerank_score", _finite_score(self.rerank_score))
        object.__setattr__(self, "metadata", _safe_metadata(self.metadata))
        if self.schema_version != 1:
            raise ValueError("evidence_schema_version")

    @classmethod
    def from_row(cls, row: dict[str, Any], *, rank: int | None = None) -> "EvidenceRef":
        return cls(
            source_path=row.get("source_path"),
            chunk_id=row.get("chunk_id") or row.get("id"),
            chunk_index=row.get("chunk_index"),
            rank=rank if rank is not None else row.get("rank"),
            score=row.get("score"),
            rerank_score=row.get("rerank_score"),
            metadata=row.get("metadata", {}),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class VerificationResult:
    status: str
    reason_code: str
    details: dict[str, str | int | bool] = field(default_factory=dict)
    rejected_reason_counts: dict[str, int] = field(default_factory=dict)
    schema_version: int = 1

    def __post_init__(self) -> None:
        if self.status not in VERIFICATION_STATUSES:
            raise ValueError("verification_status")
        if not self.reason_code or len(self.reason_code) > 96:
            raise ValueError("verification_reason_code")
        clean_details: dict[str, str | int | bool] = {}
        if isinstance(self.details, dict):
            for key, value in self.details.items():
                if key not in SAFE_VERIFICATION_DETAIL_KEYS or len(clean_details) >= 5:
                    continue
                if isinstance(value, bool):
                    clean_details[key] = value
                elif isinstance(value, int) and 0 <= value <= 10_000_000:
                    clean_details[key] = value
                elif key == "error_type" and isinstance(value, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_.]{0,63}", value):
                    clean_details[key] = value
        object.__setattr__(self, "details", clean_details)
        clean_rejected: dict[str, int] = {}
        if isinstance(self.rejected_reason_counts, dict):
            for key, value in self.rejected_reason_counts.items():
                if key in SAFE_REJECTED_REASON_KEYS and isinstance(value, int) and not isinstance(value, bool):
                    if 0 < value <= 10_000_000:
                        clean_rejected[key] = value
        object.__setattr__(self, "rejected_reason_counts", clean_rejected)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def verify_online_retrieval(rows: Iterable[Any], error_type: str = "") -> VerificationResult:
    if error_type:
        return VerificationResult("failed", "online_retrieval_error", {"error_type": error_type[:64]})
    count = sum(1 for _ in rows)
    if count:
        return VerificationResult("passed", "online_retrieval_returned", {"returned": count})
    return VerificationResult("degraded", "online_retrieval_no_hit", {"returned": 0})


_CLAIMS_SUBJECT_ANCHORS = (
    "保险事故", "理赔", "赔偿", "给付保险金", "保险责任",
)
_CLAIMS_PROCESS_ANCHORS = (
    "损失", "定损", "核定", "证明", "资料", "报案", "维修", "修理",
)


def verify_evidence_structure(
    rows: list[dict[str, Any]],
) -> tuple[VerificationResult, list[dict[str, Any]], list[EvidenceRef]]:
    """Validate provenance and create row/ref pairs with one authoritative id set."""
    if not rows:
        return VerificationResult("skipped", "evidence_not_available", {"accepted": 0}), [], []
    accepted_rows: list[dict[str, Any]] = []
    refs: list[EvidenceRef] = []
    seen_ids: set[str] = set()
    for fallback_rank, row in enumerate(rows, start=1):
        try:
            ref = EvidenceRef.from_row(row, rank=row.get("rank") or fallback_rank)
        except (TypeError, ValueError):
            continue
        if ref.chunk_id in seen_ids:
            continue
        seen_ids.add(ref.chunk_id)
        accepted_rows.append(row)
        refs.append(ref)
    if not refs:
        return VerificationResult(
            "degraded", "evidence_all_rejected",
            {"accepted": 0, "rejected": len(rows), "returned": len(rows)},
            {"structure": len(rows)},
        ), [], []
    structural_rejected = len(rows) - len(refs)
    return VerificationResult(
        "passed", "evidence_accepted", {"accepted": len(refs), "returned": len(rows)},
        {"structure": structural_rejected} if structural_rejected else {},
    ), accepted_rows, refs


_PROFILE_DEFAULT_GROUPS = {
    GENERAL_INSURANCE_PROFILE: GENERAL_INSURANCE_EVIDENCE_GROUPS,
    CLAIMS_GENERAL_PROFILE: CLAIMS_GENERAL_EVIDENCE_GROUPS,
    CLAIMS_LIABILITY_PROFILE: CLAIMS_LIABILITY_EVIDENCE_GROUPS,
    CLAIMS_LOSS_ASSESSMENT_PROFILE: CLAIMS_LOSS_ASSESSMENT_EVIDENCE_GROUPS,
    DRIVER_ARRANGEMENT_PROFILE: DRIVER_ARRANGEMENT_EVIDENCE_GROUPS,
    REGION_SELECTION_PROFILE: REGION_SELECTION_EVIDENCE_GROUPS,
    POLICY_RELOCATION_PROFILE: POLICY_RELOCATION_EVIDENCE_GROUPS,
    NON_LISTED_DRIVER_CLAIM_PROFILE: NON_LISTED_DRIVER_CLAIM_EVIDENCE_GROUPS,
    POLICY_ENDORSEMENT_PROFILE: POLICY_ENDORSEMENT_EVIDENCE_GROUPS,
}


def _relevance_rejection_reason(
    row: dict[str, Any],
    profile: str,
    required_evidence_groups: tuple[tuple[str, ...], ...],
) -> str:
    if profile not in _PROFILE_DEFAULT_GROUPS:
        return "profile"
    text = str(row.get("text") or "")
    metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    if profile == CLAIMS_LOSS_ASSESSMENT_PROFILE and str(metadata.get("knowledge_type") or "") not in {
        "regulation", "claims_liability",
    }:
        return "knowledge_type"
    groups = required_evidence_groups or _PROFILE_DEFAULT_GROUPS[profile]
    if not groups or any(not group or not any(anchor in text for anchor in group) for group in groups):
        return "evidence_group"
    if profile == CLAIMS_LOSS_ASSESSMENT_PROFILE:
        direct_sop = (
            any(anchor in text for anchor in ("补充", "追加", "重新", "二次", "复勘", "隐蔽", "新发现", "暗伤"))
            and any(anchor in text for anchor in ("定损", "核损", "损失", "维修", "拆解"))
        )
        material_boundary = (
            any(anchor in text for anchor in ("补充", "不完整"))
            and "损失程度" in text
            and "资料" in text
        )
        determination_boundary = (
            "请求" in text
            and any(anchor in text for anchor in ("赔偿", "给付保险金"))
            and "核定" in text
            and any(anchor in text for anchor in ("通知", "核定结果"))
        )
        return "" if direct_sop or material_boundary or determination_boundary else "profile"
    return ""


def verify_evidence_relevance(
    rows: list[dict[str, Any]],
    refs: list[EvidenceRef],
    *,
    expected_knowledge_types: Iterable[str] = (),
    relevance_profile: str = "",
    required_evidence_groups: tuple[tuple[str, ...], ...] = (),
) -> tuple[VerificationResult, list[dict[str, Any]], list[EvidenceRef]]:
    """Apply server-owned domain/anchor policy; rerank score is never the sole gate."""
    expected = frozenset(str(value) for value in expected_knowledge_types)
    accepted_rows: list[dict[str, Any]] = []
    accepted_refs: list[EvidenceRef] = []
    rejected_reason_counts: dict[str, int] = {}
    for row, ref in zip(rows, refs):
        knowledge_type = str((row.get("metadata") or {}).get("knowledge_type") or "")
        if expected and knowledge_type not in expected:
            rejected_reason_counts["knowledge_type"] = rejected_reason_counts.get("knowledge_type", 0) + 1
            continue
        rejection = _relevance_rejection_reason(row, relevance_profile, required_evidence_groups)
        if rejection:
            rejected_reason_counts[rejection] = rejected_reason_counts.get(rejection, 0) + 1
            continue
        accepted_rows.append(row)
        accepted_refs.append(ref)
    if not accepted_refs:
        return VerificationResult(
            "degraded", "evidence_low_relevance",
            {"accepted": 0, "rejected": len(rows), "returned": len(rows)},
            rejected_reason_counts,
        ), [], []
    return VerificationResult(
        "passed", "evidence_accepted",
        {
            "accepted": len(accepted_refs),
            "rejected": len(rows) - len(accepted_refs),
            "returned": len(rows),
        },
        rejected_reason_counts,
    ), accepted_rows, accepted_refs


def verify_evidence_rows(
    rows: list[dict[str, Any]],
    *,
    expected_knowledge_types: Iterable[str] = (),
    relevance_profile: str = "",
    required_evidence_groups: tuple[tuple[str, ...], ...] = (),
) -> tuple[VerificationResult, list[dict[str, Any]], list[EvidenceRef]]:
    structural, structural_rows, structural_refs = verify_evidence_structure(rows)
    if not structural_refs:
        return structural, structural_rows, structural_refs
    relevance, accepted_rows, accepted_refs = verify_evidence_relevance(
        structural_rows,
        structural_refs,
        expected_knowledge_types=expected_knowledge_types,
        relevance_profile=relevance_profile,
        required_evidence_groups=required_evidence_groups,
    )
    combined_rejections = dict(structural.rejected_reason_counts)
    for key, count in relevance.rejected_reason_counts.items():
        combined_rejections[key] = combined_rejections.get(key, 0) + count
    details = {
        "accepted": len(accepted_refs),
        "rejected": len(rows) - len(accepted_refs),
        "returned": len(rows),
    }
    return VerificationResult(
        relevance.status, relevance.reason_code, details, combined_rejections,
    ), accepted_rows, accepted_refs


def verify_citation_ids(
    citation_ids: Any,
    evidence_refs: list[EvidenceRef],
    *,
    no_evidence_fallback: bool = False,
) -> VerificationResult:
    if no_evidence_fallback:
        return VerificationResult("skipped", "citation_no_evidence_fallback", {"citation_required": False})
    if not evidence_refs:
        return VerificationResult("failed", "citation_unknown", {"accepted": 0})
    if not isinstance(citation_ids, list) or not citation_ids:
        return VerificationResult("failed", "citation_empty", {"accepted": 0})
    if any(not isinstance(item, str) or not item.strip() for item in citation_ids):
        return VerificationResult("failed", "citation_incomplete", {"accepted": 0})
    authoritative = {ref.chunk_id for ref in evidence_refs}
    cited = [item.strip() for item in citation_ids]
    if len(set(cited)) != len(cited):
        return VerificationResult("failed", "citation_duplicate", {"requested": len(cited)})
    known = [item for item in cited if item in authoritative]
    if len(known) != len(cited):
        reason = "citation_incomplete" if known else "citation_unknown"
        return VerificationResult("failed", reason, {"accepted": len(known), "requested": len(cited)})
    if any(ref.chunk_index is None for ref in evidence_refs if ref.chunk_id in set(cited)):
        return VerificationResult("degraded", "citation_legacy_index", {"accepted": len(cited)})
    return VerificationResult("passed", "citation_verified", {"accepted": len(cited)})
