"""Two-stage Milvus retrieval and business-rule decisions."""

from __future__ import annotations

import json
import math
import os
import sys
from time import perf_counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from services.agent.agent_core.observability import observe_node
from services.rag.query_focus import focus_query


DEFAULT_EMBEDDING_MODEL = "BAAI/bge-m3"
DEFAULT_RERANKER_MODEL = "BAAI/bge-reranker-v2-m3"
DEFAULT_COLLECTION = "insurance_knowledge_chunks_v500_673b2b5b521b"
KNOWN_KNOWLEDGE_TYPES = frozenset({
    "quote_rule", "product_requirement", "carrier_field", "failure_reason", "faq",
    "regulation", "industry_standard", "consumer_protection", "claims_liability",
})


def query_focus_enabled() -> bool:
    return os.getenv("RAG_QUERY_FOCUS_V1", "1").lower() not in {"0", "false", "off"}


@dataclass(frozen=True)
class RuleDecision:
    action: str
    reason: str
    user_message: str = ""

    @property
    def blocks_tool_call(self) -> bool:
        return self.action == "clarify"


def judge_rule_constraints(query: str, chunks: Iterable[dict[str, Any]]) -> RuleDecision:
    """Apply deterministic guards before an LLM consumes retrieved evidence."""
    normalized = "".join(query.split())
    compulsory_raise = "交强险" in normalized and any(word in normalized for word in ("调高", "提高", "加保额", "加额度"))
    if compulsory_raise:
        return RuleDecision(
            action="clarify",
            reason="compulsory_insurance_limit_not_user_adjustable",
            user_message="交强险责任限额通常不能由用户自行调高。你是想把商业三者险提高到 300 万或 500 万吗？",
        )

    if not list(chunks):
        return RuleDecision(action="continue", reason="no_retrieved_rule")
    return RuleDecision(action="continue", reason="retrieved_rules_available")


class TwoStageRetriever:
    """Milvus coarse retrieval followed by a BGE cross-encoder reranker."""

    def __init__(
        self,
        *,
        milvus_host: str | None = None,
        milvus_port: str | None = None,
        collection: str | None = None,
        embedding_model: str | None = None,
        reranker_model: str | None = None,
        search_ef: int | None = None,
    ) -> None:
        self.milvus_host = milvus_host or os.getenv("MILVUS_HOST", "localhost")
        self.milvus_port = milvus_port or os.getenv("MILVUS_PORT", "19530")
        self.collection = collection or os.getenv("MILVUS_COLLECTION", DEFAULT_COLLECTION)
        self.embedding_model_name = embedding_model or os.getenv("EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL)
        self.reranker_model_name = reranker_model or os.getenv("RERANKER_MODEL", DEFAULT_RERANKER_MODEL)
        self.search_ef = search_ef or int(os.getenv("MILVUS_SEARCH_EF", "64"))
        self._embedding_model: Any = None
        self._reranker: Any = None
        self.last_timings_ms: dict[str, float] = {}

    def _models(self) -> tuple[Any, Any]:
        from sentence_transformers import CrossEncoder, SentenceTransformer

        started = perf_counter()
        if self._embedding_model is None:
            self._embedding_model = SentenceTransformer(self.embedding_model_name)
        self.last_timings_ms["model_load_embedding"] = round((perf_counter() - started) * 1000, 2)
        started = perf_counter()
        if self._reranker is None:
            self._reranker = CrossEncoder(
                self.reranker_model_name,
                activation_fn=None,
                device=os.getenv("RERANKER_DEVICE") or None,
            )
        self.last_timings_ms["model_load_reranker"] = round((perf_counter() - started) * 1000, 2)
        return self._embedding_model, self._reranker

    @staticmethod
    def _quote(value: str) -> str:
        return json.dumps(value, ensure_ascii=False)

    @staticmethod
    def _knowledge_type_allowlist(values: Sequence[str] | None) -> tuple[str, ...]:
        if values is None:
            return ()
        if isinstance(values, (str, bytes)):
            raise ValueError("knowledge_types_must_be_sequence")
        normalized = tuple(dict.fromkeys(str(value).strip() for value in values))
        if not normalized:
            return ()
        if len(normalized) > len(KNOWN_KNOWLEDGE_TYPES):
            raise ValueError("knowledge_types_invalid")
        if any(value not in KNOWN_KNOWLEDGE_TYPES for value in normalized):
            raise ValueError("knowledge_type_not_allowed")
        return normalized

    def _filter(
        self,
        business_type: str,
        carrier: str | None,
        field_name: str | None,
        knowledge_types: Sequence[str] | None = None,
    ) -> str:
        filters = [f"business_type == {self._quote(business_type)}"]
        if carrier:
            filters.append(f"carrier in [{self._quote(carrier)}, \"common\"]")
        if field_name:
            filters.append(f"field_name == {self._quote(field_name)}")
        allowed_types = self._knowledge_type_allowlist(knowledge_types)
        if allowed_types:
            rendered = ", ".join(self._quote(value) for value in allowed_types)
            filters.append(f"knowledge_type in [{rendered}]")
        return " and ".join(filters)

    def retrieve(
        self,
        query: str,
        *,
        business_type: str = "quote",
        carrier: str | None = None,
        field_name: str | None = None,
        knowledge_types: Sequence[str] | None = None,
        candidate_k: int = 20,
        top_n: int = 5,
    ) -> list[dict[str, Any]]:
        with observe_node("retrieval_rerank", {"business_type": business_type}):
            allowed_types = self._knowledge_type_allowlist(knowledge_types)
            return self._retrieve(
                query, business_type, carrier, field_name, allowed_types, candidate_k, top_n,
            )

    def _retrieve(
        self,
        query: str,
        business_type: str,
        carrier: str | None,
        field_name: str | None,
        knowledge_types: tuple[str, ...],
        candidate_k: int,
        top_n: int,
    ) -> list[dict[str, Any]]:
        focus = focus_query(query)
        focus_enabled = query_focus_enabled()
        original_rows = self._retrieve_once(
            query, business_type, carrier, field_name, knowledge_types,
            candidate_k, candidate_k if focus_enabled and focus.applied else top_n,
        )
        if not focus_enabled or not focus.applied:
            return original_rows[:top_n]
        try:
            focused_rows = self._retrieve_once(
                focus.focused, business_type, carrier, field_name, knowledge_types, candidate_k, candidate_k,
            )
            merged: dict[str, dict[str, Any]] = {}
            for source_query, rows in (("original", original_rows), ("focused", focused_rows)):
                for row in rows:
                    chunk_id = str(row.get("chunk_id") or row.get("id"))
                    if not chunk_id:
                        continue
                    if chunk_id not in merged:
                        merged[chunk_id] = dict(row)
                        merged[chunk_id]["retrieval_queries"] = [source_query]
                    elif source_query not in merged[chunk_id]["retrieval_queries"]:
                        merged[chunk_id]["retrieval_queries"].append(source_query)
            rows = list(merged.values())
            if not rows:
                return original_rows[:top_n]
            reranker = self._models()[1]
            scores = reranker.predict([(focus.focused, row.get("text", "")) for row in rows], show_progress_bar=False)
            for row, score in zip(rows, scores):
                value = float(score)
                row["rerank_score"] = round(value, 6) if math.isfinite(value) else float("-inf")
                row["query_focus"] = {
                    "applied": True, "reason_code": focus.reason_code,
                    "confidence": focus.confidence,
                }
            rows = [row for row in rows if math.isfinite(row["rerank_score"])]
            rows.sort(key=lambda row: row["rerank_score"], reverse=True)
            for rank, row in enumerate(rows[:top_n], start=1):
                row["rank"] = rank
            return rows[:top_n]
        except Exception:
            # Focus is an optimization.  Original-query retrieval is the
            # correctness-preserving fallback and never changes filter scope.
            return original_rows[:top_n]

    def _retrieve_once(
        self,
        query: str,
        business_type: str,
        carrier: str | None,
        field_name: str | None,
        knowledge_types: tuple[str, ...],
        candidate_k: int,
        top_n: int,
    ) -> list[dict[str, Any]]:
        self.last_timings_ms = {}
        from pymilvus import Collection, connections

        embedding_model, reranker = self._models()
        with observe_node("milvus_retrieval", {"business_type": business_type}):
            started = perf_counter()
            connections.connect(alias="default", host=self.milvus_host, port=self.milvus_port)
            self.last_timings_ms["milvus_connect"] = round((perf_counter() - started) * 1000, 2)
            started = perf_counter()
            collection = Collection(self.collection)
            collection.load()
            self.last_timings_ms["milvus_load"] = round((perf_counter() - started) * 1000, 2)
            started = perf_counter()
            vector = embedding_model.encode([query], normalize_embeddings=True)[0].tolist()
            self.last_timings_ms["embedding"] = round((perf_counter() - started) * 1000, 2)
            started = perf_counter()
            results = collection.search(
                data=[vector], anns_field="embedding",
                param={"metric_type": "COSINE", "params": {"ef": self.search_ef}},
                limit=candidate_k,
                expr=self._filter(business_type, carrier, field_name, knowledge_types),
                output_fields=["text", "source_path", "metadata_json"],
            )
            self.last_timings_ms["milvus_search"] = round((perf_counter() - started) * 1000, 2)

        started = perf_counter()
        rows: list[dict[str, Any]] = []
        for hit in results[0]:
            entity = hit.entity
            raw_metadata = entity.get("metadata_json") or "{}"
            try:
                metadata = json.loads(raw_metadata)
            except json.JSONDecodeError:
                metadata = {}
            if not isinstance(metadata, dict):
                metadata = {}
            chunk_index = metadata.get("chunk_index")
            if isinstance(chunk_index, bool) or not isinstance(chunk_index, int) or chunk_index < 0:
                chunk_index = None
            raw_score = float(hit.score)
            if not math.isfinite(raw_score):
                continue
            chunk_id = str(hit.id)
            rows.append({
                "id": hit.id,
                "chunk_id": chunk_id,
                "chunk_index": chunk_index,
                "score": round(raw_score, 6),
                "text": entity.get("text") or "",
                "source_path": entity.get("source_path"),
                "metadata": metadata,
            })
        self.last_timings_ms["pair_build"] = round((perf_counter() - started) * 1000, 2)

        if not rows:
            self.last_timings_ms.setdefault("rerank", 0.0)
            self.last_timings_ms.setdefault("sort", 0.0)
            return []
        with observe_node("rerank", {"business_type": business_type}):
            started = perf_counter()
            scores = reranker.predict([(query, row["text"]) for row in rows], show_progress_bar=False)
            self.last_timings_ms["rerank"] = round((perf_counter() - started) * 1000, 2)
        started = perf_counter()
        for row, score in zip(rows, scores):
            rerank_score = float(score)
            row["rerank_score"] = round(rerank_score, 6) if math.isfinite(rerank_score) else float("-inf")
        rows = [row for row in rows if math.isfinite(row["rerank_score"])]
        rows.sort(key=lambda row: row["rerank_score"], reverse=True)
        self.last_timings_ms["sort"] = round((perf_counter() - started) * 1000, 2)
        returned = rows[:top_n]
        for rank, row in enumerate(returned, start=1):
            row["rank"] = rank
        return returned
