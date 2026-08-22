from dataclasses import dataclass, field
from typing import Any
from services.agent.agent_core.contracts import digest
from services.agent.agent_core.contracts import GateOutcome


@dataclass(frozen=True)
class CitationRef:
    source_path: str
    chunk_id: str
    chunk_index: int | None = None
    rank: int | None = None
    score: float | None = None
    rerank_score: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def evidence_id(self) -> str:
        return digest(f"{self.source_path}:{self.chunk_id}")

    @classmethod
    def from_row(cls, row: dict[str, Any], *, rank: int | None = None) -> "CitationRef":
        return cls(str(row.get("source_path") or ""), str(row.get("chunk_id") or row.get("id") or ""), row.get("chunk_index"), rank or row.get("rank"), row.get("score"), row.get("rerank_score"), row.get("metadata") or {})

    def to_dict(self) -> dict[str, Any]:
        return {"source_path": self.source_path, "chunk_id": self.chunk_id, "chunk_index": self.chunk_index, "rank": self.rank, "score": self.score, "rerank_score": self.rerank_score, "metadata": self.metadata, "evidence_id": self.evidence_id}


EvidenceRef = CitationRef


def verify_citation_ids(values: Any, refs: list[CitationRef], *, no_evidence_fallback: bool = False) -> GateOutcome:
    if no_evidence_fallback:
        return GateOutcome("skipped", "citation_no_evidence_fallback", {"citation_required": False})
    known = {ref.chunk_id for ref in refs} | {ref.evidence_id for ref in refs}
    if not isinstance(values, list) or not values:
        return GateOutcome("failed", "citation_empty", {})
    if len(set(values)) != len(values):
        return GateOutcome("failed", "citation_duplicate", {})
    return GateOutcome("passed", "citation_verified", {"accepted": len(values)}) if all(v in known for v in values) else GateOutcome("failed", "citation_unknown", {})


def verify_online_retrieval(rows: Any, error_type: str = "") -> GateOutcome:
    return GateOutcome("failed" if error_type else "passed" if rows else "degraded", "retrieval_error" if error_type else "retrieval_returned" if rows else "no_evidence", {"returned": len(rows or [])})


def verify_evidence_rows(rows: list[dict[str, Any]], **kwargs: Any):
    refs = [CitationRef.from_row(row, rank=row.get("rank")) for row in rows]
    return GateOutcome("passed" if refs else "degraded", "evidence_verified" if refs else "no_evidence", {"accepted": len(refs), "returned": len(rows)}), rows, refs
