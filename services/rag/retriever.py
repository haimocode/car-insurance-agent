"""Two-stage Milvus retrieval and business-rule decisions."""

from __future__ import annotations

import json
import os
import sys
from time import perf_counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from services.agent.agent_core.observability import observe_node


DEFAULT_EMBEDDING_MODEL = "BAAI/bge-m3"
DEFAULT_RERANKER_MODEL = "BAAI/bge-reranker-v2-m3"
DEFAULT_COLLECTION = "insurance_knowledge_chunks"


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

    def _filter(self, business_type: str, carrier: str | None, field_name: str | None) -> str:
        filters = [f"business_type == {self._quote(business_type)}"]
        if carrier:
            filters.append(f"carrier in [{self._quote(carrier)}, \"common\"]")
        if field_name:
            filters.append(f"field_name == {self._quote(field_name)}")
        return " and ".join(filters)

    def retrieve(
        self,
        query: str,
        *,
        business_type: str = "quote",
        carrier: str | None = None,
        field_name: str | None = None,
        candidate_k: int = 20,
        top_n: int = 5,
    ) -> list[dict[str, Any]]:
        with observe_node("retrieval_rerank", {"business_type": business_type}):
            return self._retrieve(query, business_type, carrier, field_name, candidate_k, top_n)

    def _retrieve(
        self,
        query: str,
        business_type: str,
        carrier: str | None,
        field_name: str | None,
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
                limit=candidate_k, expr=self._filter(business_type, carrier, field_name),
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
                metadata = {"raw_metadata_json": raw_metadata}
            rows.append({
                "id": hit.id,
                "score": float(hit.score),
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
            row["rerank_score"] = float(score)
        rows.sort(key=lambda row: row["rerank_score"], reverse=True)
        self.last_timings_ms["sort"] = round((perf_counter() - started) * 1000, 2)
        return rows[:top_n]
