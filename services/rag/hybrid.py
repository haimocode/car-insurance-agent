"""Version 2 hybrid retrieval.

Dense and sparse retrieval are equal participants.  A missing backend is an
unavailable retrieval result, never an implicit dense-only success.
"""

from __future__ import annotations

import json
import os
import re
import math
import threading
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from time import perf_counter
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Iterable, Mapping, Protocol, Sequence

from services.agent.agent_core.contracts import (
    CitationAnchor,
    RetrievalRequest,
    SubQueryPlan,
    RetrievalStatus,
    SufficiencyResult,
    VerifiedEvidenceBundle,
    digest,
    GateOutcome,
)


class RetrievalUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class DeadlineBudget:
    """End-to-end retrieval budget.

    Python cannot safely kill a running native/model thread.  Callers therefore
    abandon late futures, fail closed, and rely on the shared bulkhead to bound
    the amount of work that can continue in the background.
    """

    started: float
    deadline_ms: int
    deadline_at_monotonic: float

    def elapsed_ms(self) -> float:
        return (perf_counter() - self.started) * 1000

    def remaining_ms(self) -> float:
        return max(0.0, (float(self.deadline_at_monotonic) - perf_counter()) * 1000)

    def check(self, stage: str) -> None:
        if self.remaining_ms() <= 0:
            raise RetrievalUnavailable(f"retrieval_deadline_exceeded:{stage}")


_BULKHEAD_LOCK = threading.Lock()
_BULKHEAD: ThreadPoolExecutor | None = None
_BULKHEAD_WORKERS = 0
_BULKHEAD_QUEUE_SIZE = -1
_BULKHEAD_SLOTS: threading.BoundedSemaphore | None = None


def _bulkhead_resources() -> tuple[ThreadPoolExecutor, threading.BoundedSemaphore]:
    global _BULKHEAD, _BULKHEAD_WORKERS, _BULKHEAD_QUEUE_SIZE, _BULKHEAD_SLOTS
    try:
        workers = int(os.getenv("RAG_RETRIEVAL_BULKHEAD_WORKERS", "4"))
    except ValueError:
        workers = 4
    try:
        queue_size = int(os.getenv("RAG_RETRIEVAL_BULKHEAD_QUEUE_SIZE", "8"))
    except ValueError:
        queue_size = 8
    workers = max(1, min(32, workers))
    queue_size = max(0, min(256, queue_size))
    with _BULKHEAD_LOCK:
        if (
            _BULKHEAD is None
            or _BULKHEAD_SLOTS is None
            or _BULKHEAD_WORKERS != workers
            or _BULKHEAD_QUEUE_SIZE != queue_size
        ):
            if _BULKHEAD is not None:
                _BULKHEAD.shutdown(wait=False, cancel_futures=True)
            _BULKHEAD = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="rag-v2-bulkhead")
            _BULKHEAD_WORKERS = workers
            _BULKHEAD_QUEUE_SIZE = queue_size
            _BULKHEAD_SLOTS = threading.BoundedSemaphore(workers + queue_size)
        return _BULKHEAD, _BULKHEAD_SLOTS


def _bulkhead_submit(function: Any, /, *args: Any, **kwargs: Any) -> Future:
    executor, slots = _bulkhead_resources()
    if not slots.acquire(blocking=False):
        raise RetrievalUnavailable("bulkhead_rejected")
    try:
        future = executor.submit(function, *args, **kwargs)
    except Exception:
        slots.release()
        raise
    future.add_done_callback(lambda _future, owned_slots=slots: owned_slots.release())
    return future


def _future_result_or_timeout(future: Future, budget: DeadlineBudget, stage: str) -> Any:
    remaining = budget.remaining_ms()
    if remaining <= 0:
        future.cancel()
        raise RetrievalUnavailable(f"retrieval_deadline_exceeded:{stage}")
    done, pending = wait({future}, timeout=remaining / 1000, return_when=FIRST_COMPLETED)
    if pending:
        future.cancel()
        raise RetrievalUnavailable(f"retrieval_deadline_exceeded:{stage}")
    return next(iter(done)).result()


@dataclass(frozen=True)
class RuleDecision:
    action: str
    reason: str
    user_message: str = ""

    @property
    def blocks_tool_call(self) -> bool:
        return self.action == "clarify"


def judge_rule_constraints(query: str, chunks: Iterable[dict[str, Any]]) -> RuleDecision:
    normalized = "".join(str(query or "").split())
    if "交强险" in normalized and any(word in normalized for word in ("调高", "提高", "加保额", "加额度")):
        return RuleDecision("clarify", "compulsory_insurance_limit_not_user_adjustable", "交强险责任限额通常不能由用户自行调高。你是想把商业三者险提高到 300 万或 500 万吗？")
    return RuleDecision("continue", "retrieved_evidence_available" if list(chunks) else "no_retrieved_evidence")


class DenseBackend(Protocol):
    def search(self, request: RetrievalRequest, limit: int) -> list[dict[str, Any]]: ...


class SparseBackend(Protocol):
    def search(self, request: RetrievalRequest, limit: int) -> list[dict[str, Any]]: ...


class LazyBGEReranker:
    """Load the configured cross encoder once; absence is not a success path."""

    def __init__(self, model_name: str | None = None, device: str | None = None) -> None:
        self.model_name = model_name or os.getenv("RERANKER_MODEL", "BAAI/bge-reranker-v2-m3")
        self.device = device if device is not None else (os.getenv("RERANKER_DEVICE") or None)
        self._model: Any = None

    def predict(self, pairs: Sequence[tuple[str, str]], *, show_progress_bar: bool = False) -> Any:
        if self._model is None:
            from sentence_transformers import CrossEncoder
            self._model = CrossEncoder(self.model_name, activation_fn=None, device=self.device)
        return self._model.predict(pairs, show_progress_bar=show_progress_bar)

    def prewarm(self) -> None:
        self.predict((("车险", "交强险是机动车交通事故责任强制保险。"),), show_progress_bar=False)


class RemoteHttpReranker:
    """Small JSON/HTTP reranker adapter.

    Expected request: {"pairs":[[query, text], ...], "model": "..."}
    Expected response: {"scores":[0.1, ...]}
    """

    def __init__(self, *, endpoint: str, api_key: str, model: str, timeout_seconds: float = 1.5,
                 allowed_hosts: set[str] | None = None) -> None:
        parsed = urllib.parse.urlparse(endpoint)
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or not host:
            raise ValueError("remote_reranker_endpoint_invalid")
        if not allowed_hosts or host not in allowed_hosts:
            raise ValueError("remote_reranker_host_not_allowed")
        if not api_key:
            raise ValueError("remote_reranker_api_key_missing")
        if timeout_seconds <= 0:
            raise ValueError("remote_reranker_timeout_invalid")
        self.endpoint = endpoint
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds

    @classmethod
    def from_env(cls) -> "RemoteHttpReranker":
        raw_hosts = os.getenv("RERANKER_ALLOWED_HOSTS", "")
        allowed = {part.strip().lower() for part in raw_hosts.split(",") if part.strip()}
        return cls(
            endpoint=os.getenv("RERANKER_ENDPOINT", ""),
            api_key=os.getenv("RERANKER_API_KEY", ""),
            model=os.getenv("RERANKER_MODEL", "BAAI/bge-reranker-v2-m3"),
            timeout_seconds=float(os.getenv("RERANKER_TIMEOUT_SECONDS", "1.5")),
            allowed_hosts=allowed,
        )

    def predict(self, pairs: Sequence[tuple[str, str]], *, show_progress_bar: bool = False) -> list[float]:
        payload = json.dumps({"model": self.model, "pairs": list(pairs)}, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            self.endpoint,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                body = response.read(1024 * 1024)
        except (OSError, urllib.error.URLError, TimeoutError) as exc:
            raise RetrievalUnavailable("remote_reranker_unavailable") from exc
        try:
            data = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RetrievalUnavailable("remote_reranker_schema_invalid") from exc
        scores = data.get("scores") if isinstance(data, Mapping) else None
        if not isinstance(scores, list) or len(scores) != len(pairs):
            raise RetrievalUnavailable("remote_reranker_schema_invalid")
        parsed_scores: list[float] = []
        for value in scores:
            try:
                score = float(value)
            except (TypeError, ValueError) as exc:
                raise RetrievalUnavailable("remote_reranker_schema_invalid") from exc
            if not math.isfinite(score):
                raise RetrievalUnavailable("remote_reranker_schema_invalid")
            parsed_scores.append(score)
        return parsed_scores


def _tokens(text: str) -> list[str]:
    # Chinese character bigrams and word/number runs provide a dependency-free
    # BM25 index suitable for the versioned corpus used by this service.
    value = re.sub(r"\s+", "", str(text or "").lower())
    chars = [ch for ch in value if "\u4e00" <= ch <= "\u9fff"]
    grams = ["".join(chars[i:i + 2]) for i in range(max(0, len(chars) - 1))]
    words = re.findall(r"[a-z0-9_]+", value)
    return grams + words


@dataclass
class BM25Index:
    rows: list[dict[str, Any]]
    manifest_version: str = ""
    corpus_version: str = ""
    k1: float = 1.2
    b: float = 0.75

    def __post_init__(self) -> None:
        manifests = {
            str(row.get("metadata", {}).get("manifest_version") or "")
            for row in self.rows if isinstance(row.get("metadata"), Mapping)
        } - {""}
        corpora = {
            str(row.get("metadata", {}).get("corpus_version") or "")
            for row in self.rows if isinstance(row.get("metadata"), Mapping)
        } - {""}
        if len(manifests) > 1 or len(corpora) > 1:
            raise RetrievalUnavailable("bm25_index_version_inconsistent")
        if not self.manifest_version and manifests:
            self.manifest_version = next(iter(manifests))
        if not self.corpus_version and corpora:
            self.corpus_version = next(iter(corpora))
        if manifests and self.manifest_version not in manifests:
            raise RetrievalUnavailable("bm25_manifest_version_mismatch")
        if corpora and self.corpus_version not in corpora:
            raise RetrievalUnavailable("bm25_corpus_version_mismatch")
        self._row_by_chunk = {
            str(row.get("chunk_id") or row.get("id") or ""): row
            for row in self.rows if row.get("chunk_id") or row.get("id")
        }
        self._doc_tokens = [_tokens(str(row.get("text") or "")) for row in self.rows]
        self._lengths = [len(tokens) for tokens in self._doc_tokens]
        self._avgdl = sum(self._lengths) / max(1, len(self._lengths))
        self._df: Counter[str] = Counter(token for tokens in self._doc_tokens for token in set(tokens))

    @classmethod
    def from_jsonl(cls, path: str | Path, *, manifest_version: str = "", corpus_version: str = "") -> "BM25Index":
        rows: list[dict[str, Any]] = []
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            data = json.loads(line)
            if isinstance(data, dict) and data.get("text"):
                rows.append(dict(data))
        return cls(rows, manifest_version=manifest_version, corpus_version=corpus_version)

    def search(self, request: RetrievalRequest, limit: int) -> list[dict[str, Any]]:
        query_tokens = _tokens(request.lexical_query)
        if not query_tokens or not self.rows:
            return []
        n = len(self.rows)
        scored: list[tuple[float, dict[str, Any]]] = []
        for idx, row in enumerate(self.rows):
            if not _matches_filters(row, request.hard_filters, request.knowledge_types):
                continue
            metadata = row.get("metadata") if isinstance(row.get("metadata"), Mapping) else {}
            if metadata.get("corpus_version") != request.corpus_version or metadata.get("manifest_version") != request.manifest_version:
                continue
            tokens = self._doc_tokens[idx]
            tf = Counter(tokens)
            score = 0.0
            for token in query_tokens:
                frequency = tf.get(token, 0)
                if not frequency:
                    continue
                df = self._df.get(token, 0)
                idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
                norm = frequency + self.k1 * (1 - self.b + self.b * len(tokens) / max(1.0, self._avgdl))
                score += idf * frequency * (self.k1 + 1) / norm
            if score > 0:
                result = dict(row)
                result["score"] = round(score, 6)
                result["retrieval_channel"] = "bm25"
                scored.append((score, result))
        scored.sort(key=lambda item: item[0], reverse=True)
        output = [row for _, row in scored[:limit]]
        for rank, row in enumerate(output, 1):
            row["rank"] = rank
        return output


class DenseMilvusBackend:
    """Milvus dense adapter with no sparse/fallback semantics."""

    def __init__(self, *, host: str | None = None, port: str | None = None, collection: str | None = None) -> None:
        self.host = host or os.getenv("MILVUS_HOST", "localhost")
        self.port = port or os.getenv("MILVUS_PORT", "19530")
        self.collection = collection or os.getenv("MILVUS_COLLECTION", "")
        self.embedding_model_name = os.getenv("EMBEDDING_MODEL", "BAAI/bge-m3")
        self._embedding_model: Any = None

    def search(self, request: RetrievalRequest, limit: int) -> list[dict[str, Any]]:
        from pymilvus import Collection, connections
        from sentence_transformers import SentenceTransformer
        if self._embedding_model is None:
            self._embedding_model = SentenceTransformer(self.embedding_model_name)
        connections.connect(alias="agent_v2", host=self.host, port=self.port)
        if not self.collection:
            raise RetrievalUnavailable("milvus_collection_not_configured")
        collection = Collection(self.collection, using="agent_v2")
        self._ensure_filter_schema(collection)
        collection.load()
        vector = self._embedding_model.encode([request.semantic_query], normalize_embeddings=True)[0].tolist()
        expr = _milvus_filter(request)
        results = collection.search(
            data=[vector], anns_field="embedding", param={"metric_type": "COSINE", "params": {"ef": int(os.getenv("MILVUS_SEARCH_EF", "64"))}},
            limit=limit, expr=expr, output_fields=["text", "source_path", "metadata_json"], using="agent_v2",
        )
        output: list[dict[str, Any]] = []
        for hit in results[0]:
            entity = hit.entity
            try:
                metadata = json.loads(entity.get("metadata_json") or "{}")
            except json.JSONDecodeError:
                metadata = {}
            row = {
                "id": str(hit.id), "chunk_id": str(hit.id), "text": entity.get("text") or "",
                "source_path": entity.get("source_path") or metadata.get("source_path"),
                "metadata": metadata if isinstance(metadata, dict) else {},
                "score": float(hit.score), "retrieval_channel": "dense",
            }
            row["chunk_index"] = row["metadata"].get("chunk_index")
            output.append(row)
        return output

    @staticmethod
    def _ensure_filter_schema(collection: Any) -> None:
        """Fail closed when the collection cannot enforce every hard filter."""
        schema = getattr(collection, "schema", None)
        fields = getattr(schema, "fields", None)
        names = {str(getattr(field, "name", "")) for field in fields} if fields is not None else set()
        required = {"business_type", "tenant_id", "subject_id", "vehicle_ref", "scope", "carrier", "corpus_version", "manifest_version", "knowledge_type", "status"}
        if not names or not required.issubset(names):
            raise RetrievalUnavailable("milvus_filter_schema_incomplete")


def _matches_filters(row: Mapping[str, Any], filters: Mapping[str, Any], knowledge_types: Sequence[str]) -> bool:
    metadata = row.get("metadata") if isinstance(row.get("metadata"), Mapping) else {}
    scope = str(metadata.get("scope") or "")
    if not filters.get("tenant_id") or not filters.get("subject_id") or filters.get("status") != "effective" or not scope:
        return False
    for key, expected in filters.items():
        if key in {"tenant_id", "subject_id", "vehicle_ref"}:
            # Every row must explicitly declare its visibility.  A public row
            # is allowed only with scope=common; missing metadata is denied.
            if scope == "common" and expected:
                continue
            if metadata.get(key) != expected:
                return False
        elif key != "business_type" and key != "carrier" and metadata.get(key) != expected:
            return False
        elif key == "carrier" and metadata.get(key) not in {expected, "common"}:
            return False
        elif key == "business_type" and metadata.get(key) != expected:
            return False
    return bool(scope) and (not knowledge_types or str(metadata.get("knowledge_type") or "") in set(knowledge_types))


def _milvus_filter(request: RetrievalRequest) -> str:
    def quote(value: Any) -> str:
        return json.dumps(str(value), ensure_ascii=False)
    if request.hard_filters.get("status") != "effective":
        raise RetrievalUnavailable("retrieval_status_filter_missing")
    parts = [f"business_type == {quote(request.business_type)}", 'status == "effective"']
    carrier = request.hard_filters.get("carrier")
    for key in ("tenant_id", "subject_id", "vehicle_ref"):
        value = request.hard_filters.get(key)
        if value:
            if key == "tenant_id":
                parts.append(f"({key} == {quote(value)} or scope == \"common\")")
            else:
                parts.append(f"({key} == {quote(value)} or scope == \"common\")")
    carrier = request.hard_filters.get("carrier")
    if carrier:
        parts.append(f"carrier in [{quote(carrier)}, \"common\"]")
    if request.corpus_version:
        parts.append(f"corpus_version == {quote(request.corpus_version)}")
    if request.manifest_version:
        parts.append(f"manifest_version == {quote(request.manifest_version)}")
    if request.knowledge_types:
        parts.append("knowledge_type in [" + ",".join(quote(v) for v in request.knowledge_types) + "]")
    return " and ".join(parts)


def _rrf_multi(channels_input: Sequence[tuple[str, Iterable[dict[str, Any]]]], *, limit: int) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    scores: dict[str, float] = {}
    channels: dict[str, set[str]] = {}
    subqueries: dict[str, set[str]] = {}
    for channel_key, rows in channels_input:
        channel = channel_key.split(":", 1)[0]
        for rank, source in enumerate(rows, 1):
            chunk_id = str(source.get("chunk_id") or source.get("id") or "")
            if not chunk_id:
                continue
            merged.setdefault(chunk_id, dict(source))
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (60 + rank)
            channels.setdefault(chunk_id, set()).add(channel)
            subquery_id = str(source.get("subquery_id") or "q0")
            subqueries.setdefault(chunk_id, set()).add(subquery_id)

    output = []
    for chunk_id in sorted(merged, key=lambda key: scores[key], reverse=True)[:limit]:
        row = merged[chunk_id]
        row["chunk_id"] = chunk_id
        row["rrf_score"] = round(scores[chunk_id], 8)
        row["retrieval_channels"] = sorted(channels[chunk_id])
        row["subquery_ids"] = sorted(subqueries[chunk_id])
        output.append(row)
    for rank, row in enumerate(output, 1):
        row["rank"] = rank
    return output


def _rrf(dense: Iterable[dict[str, Any]], sparse: Iterable[dict[str, Any]], *, limit: int) -> list[dict[str, Any]]:
    return _rrf_multi((("dense:q0", dense), ("bm25:q0", sparse)), limit=limit)


def build_subquery_plan(request: RetrievalRequest, *, max_subqueries: int = 3) -> SubQueryPlan:
    """Bounded deterministic decomposition; every child inherits the exact hard scope."""
    def pieces(value: str) -> list[str]:
        normalized = re.sub(r"(?:另外|同时|以及|还想问|再问一下)", "；", value)
        values = [piece.strip(" ，,。.!！?？;；") for piece in re.split(r"[;；?？]+", normalized)]
        return list(dict.fromkeys(piece for piece in values if len(piece) >= 4))
    lexical_parts = pieces(request.lexical_query)
    semantic_parts = pieces(request.semantic_query)
    query_pairs = [(request.semantic_query, request.lexical_query)]
    if len(lexical_parts) > 1:
        query_pairs.extend(
            (semantic_parts[index] if index < len(semantic_parts) else lexical, lexical)
            for index, lexical in enumerate(lexical_parts)
        )
    children = tuple(
        replace(
            request,
            semantic_query=semantic[:1000], lexical_query=lexical[:1000],
            subquery_id=f"q{index}", fingerprint="",
        )
        for index, (semantic, lexical) in enumerate(query_pairs[:max_subqueries])
    )
    return SubQueryPlan(digest((request.fingerprint, tuple(query_pairs[:max_subqueries]))), children, max_subqueries)


_DEFAULT_RERANKER = object()


class HybridRetriever:
    def __init__(self, *, dense: DenseBackend | None = None, sparse: SparseBackend | None = None, reranker: Any = _DEFAULT_RERANKER, corpus_manifest: str | None = None, collection: str | None = None) -> None:
        self.dense = dense or DenseMilvusBackend(collection=collection)
        self.sparse = sparse or self._load_sparse(corpus_manifest)
        self.reranker = self._default_reranker() if reranker is _DEFAULT_RERANKER else reranker
        self.last_status = RetrievalStatus.UNAVAILABLE
        self.last_reason_code = "not_run"
        self.last_attempt = 0
        self.last_timings_ms: dict[str, float] = {}

    @staticmethod
    def _default_reranker() -> Any:
        mode = os.getenv("RERANKER_MODE", "local").strip().lower()
        runtime_mode = os.getenv("AGENT_RUNTIME_MODE", "production").strip().lower()
        if mode in {"", "off", "none", "disabled"}:
            if runtime_mode == "production":
                raise ValueError("reranker_required_in_production")
            return None
        if mode == "remote":
            return RemoteHttpReranker.from_env()
        if mode != "local":
            raise ValueError("reranker_mode_invalid")
        if runtime_mode == "production":
            raise ValueError("local_reranker_forbidden_in_production")
        return LazyBGEReranker()

    def prewarm(self) -> dict[str, float]:
        started = perf_counter()
        if hasattr(self.dense, "_embedding_model") and getattr(self.dense, "_embedding_model", None) is None:
            try:
                from sentence_transformers import SentenceTransformer
                self.dense._embedding_model = SentenceTransformer(getattr(self.dense, "embedding_model_name"))
            except Exception as exc:
                raise RetrievalUnavailable("embedding_prewarm_failed") from exc
        if hasattr(self.reranker, "prewarm"):
            self.reranker.prewarm()
        return {"prewarm_ms": round((perf_counter() - started) * 1000, 3)}

    @staticmethod
    def _load_sparse(path: str | None) -> BM25Index:
        corpus_path = path or os.getenv("RAG_BM25_CORPUS_PATH", "")
        manifest = os.getenv("RAG_CORPUS_MANIFEST_VERSION", "")
        corpus_version = os.getenv("RAG_CORPUS_VERSION", "")
        if not corpus_path:
            return BM25Index([], manifest_version=manifest, corpus_version=corpus_version)
        return BM25Index.from_jsonl(corpus_path, manifest_version=manifest, corpus_version=corpus_version)

    @property
    def corpus_version(self) -> str:
        return str(getattr(self.sparse, "corpus_version", "") or "")

    @property
    def manifest_version(self) -> str:
        return str(getattr(self.sparse, "manifest_version", "") or "")

    def retrieve(self, request: RetrievalRequest, *, candidate_k: int = 50, top_n: int = 5) -> VerifiedEvidenceBundle:
        if request.attempt > 2:
            raise RetrievalUnavailable("retrieval_attempt_exhausted")
        if not getattr(self.sparse, "manifest_version", "") or not getattr(self.sparse, "rows", None):
            raise RetrievalUnavailable("bm25_index_unavailable")
        required_sparse = {
            "business_type", "tenant_id", "subject_id", "vehicle_ref", "scope",
            "corpus_version", "manifest_version", "knowledge_type", "status",
        }
        if any(
            not isinstance(row.get("metadata"), Mapping)
            or any(not str(row["metadata"].get(key) or "").strip() for key in required_sparse)
            for row in getattr(self.sparse, "rows", ())
        ):
            raise RetrievalUnavailable("bm25_filter_schema_incomplete")
        if request.manifest_version != self.manifest_version or request.corpus_version != self.corpus_version:
            raise RetrievalUnavailable("retrieval_corpus_version_mismatch")
        if request.hard_filters.get("status") != "effective":
            raise RetrievalUnavailable("retrieval_status_filter_missing")
        runtime_mode = os.getenv("AGENT_RUNTIME_MODE", "production").strip().lower()
        if runtime_mode == "production" and self.reranker is None:
            raise RetrievalUnavailable("reranker_required_in_production")
        if runtime_mode == "production" and isinstance(self.reranker, LazyBGEReranker):
            raise RetrievalUnavailable("local_reranker_forbidden_in_production")
        self.last_attempt = request.attempt
        started = perf_counter()
        budget = DeadlineBudget(started, request.deadline_ms, request.deadline_at_monotonic)
        self.last_timings_ms = {}
        def timed_search(backend: Any, target_request: RetrievalRequest, limit: int) -> tuple[list[dict[str, Any]], float]:
            channel_started = perf_counter()
            values = backend.search(target_request, limit)
            return values, round((perf_counter() - channel_started) * 1000, 3)
        try:
            budget.check("planning")
            plan = build_subquery_plan(request)
            channel_rows: list[tuple[str, list[dict[str, Any]]]] = []
            dense_ms = 0.0
            sparse_ms = 0.0
            for child in plan.requests:
                dense_future = _bulkhead_submit(timed_search, self.dense, child, candidate_k)
                try:
                    sparse_future = _bulkhead_submit(timed_search, self.sparse, child, candidate_k)
                except Exception:
                    dense_future.cancel()
                    raise
                done, pending = wait(
                    {dense_future, sparse_future},
                    timeout=budget.remaining_ms() / 1000,
                )
                if pending:
                    for future in pending:
                        future.cancel()
                    self.last_status = RetrievalStatus.UNAVAILABLE
                    self.last_reason_code = f"retrieval_deadline_exceeded:{child.subquery_id}:backend"
                    self.last_timings_ms["abandoned_late_results"] = float(len(pending))
                    raise RetrievalUnavailable(self.last_reason_code)
                dense, child_dense_ms = dense_future.result()
                sparse, child_sparse_ms = sparse_future.result()
                # Treat backends as untrusted. Reapply the exact request hard
                # filters before any row can influence RRF scores or ranking.
                budget.check(f"{child.subquery_id}:filter")
                dense = [row for row in dense if _matches_filters(row, child.hard_filters, child.knowledge_types)]
                sparse = [row for row in sparse if _matches_filters(row, child.hard_filters, child.knowledge_types)]
                for row in dense:
                    row["subquery_id"] = child.subquery_id
                for row in sparse:
                    row["subquery_id"] = child.subquery_id
                channel_rows.extend(((f"dense:{child.subquery_id}", dense), (f"bm25:{child.subquery_id}", sparse)))
                dense_ms += child_dense_ms
                sparse_ms += child_sparse_ms
            self.last_timings_ms.update({"dense": round(dense_ms, 3), "bm25": round(sparse_ms, 3), "subqueries": float(len(plan.requests))})
        except RetrievalUnavailable:
            raise
        except Exception as exc:
            self.last_status = RetrievalStatus.UNAVAILABLE
            self.last_reason_code = f"backend_unavailable:{type(exc).__name__}"
            raise RetrievalUnavailable(self.last_reason_code) from exc
        budget.check("backend")
        fusion_started = perf_counter()
        rows = _rrf_multi(channel_rows, limit=max(30, top_n))
        self.last_timings_ms["rrf"] = round((perf_counter() - fusion_started) * 1000, 3)
        budget.check("rrf")
        if not rows:
            self.last_status = RetrievalStatus.NO_EVIDENCE
            self.last_reason_code = "no_evidence"
            return VerifiedEvidenceBundle(request.request_id, RetrievalStatus.NO_EVIDENCE, reason_code="no_evidence", attempt=request.attempt, fingerprint=request.fingerprint)
        rerank_started = perf_counter()
        try:
            rerank_future = _bulkhead_submit(self._rerank, request, rows)
            reranked = _future_result_or_timeout(rerank_future, budget, "rerank")
            budget.check("rerank")
            rows = self._expand_parent_context(request, reranked[:top_n])
            budget.check("expand")
        except RetrievalUnavailable as exc:
            self.last_status = RetrievalStatus.UNAVAILABLE
            self.last_reason_code = str(exc) or "retrieval_unavailable"
            raise
        except Exception as exc:
            self.last_status = RetrievalStatus.UNAVAILABLE
            self.last_reason_code = f"reranker_unavailable:{type(exc).__name__}"
            raise RetrievalUnavailable(self.last_reason_code) from exc
        for rank, row in enumerate(rows, 1):
            row["rank"] = rank
        self.last_timings_ms["rerank_and_expand"] = round((perf_counter() - rerank_started) * 1000, 3)
        self.last_timings_ms["total"] = round((perf_counter() - started) * 1000, 3)
        citations = tuple(anchor for row in rows if (anchor := _citation(row, request)) is not None)
        if len(citations) != len(rows):
            self.last_status = RetrievalStatus.DEGRADED
            self.last_reason_code = "evidence_provenance_incomplete"
            return VerifiedEvidenceBundle(request.request_id, RetrievalStatus.DEGRADED, (), citations, self.last_reason_code, request.attempt, request.fingerprint)
        self.last_status = RetrievalStatus.PASSED
        self.last_reason_code = "hybrid_evidence_verified"
        return VerifiedEvidenceBundle(request.request_id, RetrievalStatus.PASSED, tuple(rows), citations, self.last_reason_code, request.attempt, request.fingerprint)

    def retrieve_with_retry(self, request: RetrievalRequest, retry_request: RetrievalRequest | None = None,
                            *, candidate_k: int = 50, top_n: int = 5) -> VerifiedEvidenceBundle:
        """Allow exactly one retry only for a degraded result with progress."""
        first = self.retrieve(request, candidate_k=candidate_k, top_n=top_n)
        if first.status != RetrievalStatus.DEGRADED or retry_request is None:
            return first
        if retry_request.attempt != 2 or retry_request.fingerprint == request.fingerprint:
            return first
        if retry_request.deadline_at_monotonic != request.deadline_at_monotonic:
            return first
        return self.retrieve(retry_request, candidate_k=candidate_k, top_n=top_n)

    def _rerank(self, request: RetrievalRequest, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if self.reranker is None:
            return rows
        scores = self.reranker.predict([(request.semantic_query, row.get("text", "")) for row in rows], show_progress_bar=False)
        try:
            score_count = len(scores)
        except TypeError as exc:
            raise RetrievalUnavailable("reranker_schema_invalid") from exc
        if score_count != len(rows):
            raise RetrievalUnavailable("reranker_schema_invalid")
        for row, score in zip(rows, scores):
            try:
                parsed = float(score)
            except (TypeError, ValueError) as exc:
                raise RetrievalUnavailable("reranker_schema_invalid") from exc
            if not math.isfinite(parsed):
                raise RetrievalUnavailable("reranker_schema_invalid")
            row["rerank_score"] = round(parsed, 6)
        return sorted(rows, key=lambda row: float(row.get("rerank_score", row.get("rrf_score", 0))), reverse=True)

    def _expand_parent_context(self, request: RetrievalRequest, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Attach only same-scope, same-version parent context from the sparse corpus."""
        row_by_chunk = getattr(self.sparse, "_row_by_chunk", {})
        for row in rows:
            metadata = row.get("metadata") if isinstance(row.get("metadata"), Mapping) else {}
            parent_ids = metadata.get("parent_chunk_ids", ())
            validated: list[str] = []
            contexts: list[dict[str, str]] = []
            if isinstance(parent_ids, (list, tuple)):
                for parent_id in parent_ids[:3]:
                    parent = row_by_chunk.get(str(parent_id))
                    parent_meta = parent.get("metadata") if isinstance(parent, Mapping) and isinstance(parent.get("metadata"), Mapping) else {}
                    if not parent or not _matches_filters(parent, request.hard_filters, request.knowledge_types):
                        continue
                    if parent_meta.get("corpus_version") != request.corpus_version or parent_meta.get("manifest_version") != request.manifest_version:
                        continue
                    validated.append(str(parent_id))
                    contexts.append({"chunk_id": str(parent_id), "text": str(parent.get("text") or "")[:1600]})
            clean_meta = dict(metadata)
            clean_meta["validated_parent_chunk_ids"] = validated
            row["metadata"] = clean_meta
            if contexts:
                row["parent_contexts"] = contexts
        return rows


def _citation(row: Mapping[str, Any], request: RetrievalRequest) -> CitationAnchor | None:
    metadata = row.get("metadata") if isinstance(row.get("metadata"), Mapping) else {}
    source = str(row.get("source_path") or metadata.get("source_path") or "")
    chunk_id = str(row.get("chunk_id") or row.get("id") or "")
    chunk_index = metadata.get("chunk_index") if isinstance(metadata.get("chunk_index"), int) else row.get("chunk_index")
    corpus_version = str(request.corpus_version or metadata.get("corpus_version") or "")
    manifest_version = str(metadata.get("manifest_version") or getattr(request, "manifest_version", "") or "")
    if metadata.get("status") != "effective":
        return None
    if metadata.get("corpus_version") not in (None, "", request.corpus_version):
        return None
    if metadata.get("manifest_version") not in (None, "", request.manifest_version):
        return None
    if (
        not source or source.startswith(("/", "\\")) or "://" in source
        or re.match(r"^[A-Za-z]:[\\/]", source) or any(part == ".." for part in re.split(r"[/\\]", source))
        or "\x00" in source or "\\" in source
    ):
        return None
    raw_score = row.get("rerank_score", row.get("score", row.get("rrf_score")))
    try:
        score = float(raw_score)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(score) or not isinstance(chunk_index, int) or not corpus_version or not manifest_version:
        return None
    raw_spans = metadata.get("exact_spans", ()) or ((0, len(str(row.get("text") or ""))),)
    spans: list[tuple[int, int]] = []
    if raw_spans:
        if not isinstance(raw_spans, (list, tuple)):
            return None
        for span in raw_spans:
            if not isinstance(span, (list, tuple)) or len(span) != 2 or not all(isinstance(v, int) for v in span) or span[0] < 0 or span[1] < span[0]:
                return None
            spans.append((span[0], span[1]))
    raw_context = metadata.get("validated_parent_chunk_ids", ())
    if raw_context and (not isinstance(raw_context, (list, tuple)) or any(not str(v).strip() for v in raw_context)):
        return None
    rounded = round(score, 6)
    return CitationAnchor(
        evidence_id=digest(f"{request.request_id}:{source}:{chunk_id}"), source_path=source,
        chunk_id=chunk_id, chunk_index=chunk_index,
        anchor_ref=f"{source}#{chunk_id}", exact_spans=tuple(spans), context_refs=tuple(str(v) for v in raw_context or ()),
        corpus_version=corpus_version, manifest_version=manifest_version,
        score=score, score_rounded=rounded, rank=int(row.get("rank") or 0),
    )


def assess_sufficiency(bundle: VerifiedEvidenceBundle, *, required_groups: Sequence[str] | Sequence[Sequence[str]] = ()) -> SufficiencyResult:
    if bundle.status == RetrievalStatus.UNAVAILABLE:
        return SufficiencyResult(RetrievalStatus.UNAVAILABLE, "retrieval_unavailable")
    if bundle.status == RetrievalStatus.NO_EVIDENCE or not bundle.evidence:
        return SufficiencyResult(RetrievalStatus.NO_EVIDENCE, "no_evidence", retry_allowed=False)
    texts = " ".join(str(row.get("text") or "") for row in bundle.evidence)
    missing = tuple(
        "|".join(group) if isinstance(group, (tuple, list)) else str(group)
        for group in required_groups
        if group and (not any(token in texts for token in group) if isinstance(group, (tuple, list)) else str(group) not in texts)
    )
    if missing:
        return SufficiencyResult(RetrievalStatus.DEGRADED, "evidence_groups_missing", (), missing, True)
    return SufficiencyResult(RetrievalStatus.PASSED, "evidence_sufficient", tuple(required_groups), (), False)


def verify_evidence_bundle(
    bundle: VerifiedEvidenceBundle | None,
    *,
    expected_knowledge_types: Sequence[str] = (),
    required_groups: Sequence[Sequence[str]] = (),
) -> tuple[GateOutcome, list[dict[str, Any]], tuple[CitationAnchor, ...]]:
    if bundle is None:
        return GateOutcome("failed", "retrieval_unavailable", {"accepted": 0}), [], ()
    if bundle.status == RetrievalStatus.UNAVAILABLE:
        return GateOutcome("failed", "retrieval_unavailable", {"accepted": 0}), [], ()
    if not bundle.evidence or not bundle.citations:
        return GateOutcome("degraded", "no_evidence", {"accepted": 0}), [], ()
    accepted: list[dict[str, Any]] = []
    anchors: list[CitationAnchor] = []
    rejected: dict[str, int] = {}
    by_chunk = {anchor.chunk_id: anchor for anchor in bundle.citations}
    for row in bundle.evidence:
        metadata = row.get("metadata") if isinstance(row.get("metadata"), Mapping) else {}
        if metadata.get("status") != "effective":
            rejected["status"] = rejected.get("status", 0) + 1
            continue
        if expected_knowledge_types and str(metadata.get("knowledge_type") or "") not in set(expected_knowledge_types):
            rejected["knowledge_type"] = rejected.get("knowledge_type", 0) + 1
            continue
        chunk_id = str(row.get("chunk_id") or row.get("id") or "")
        anchor = by_chunk.get(chunk_id)
        if anchor is None or not anchor.source_path or anchor.chunk_index is None or not anchor.corpus_version or not anchor.manifest_version:
            rejected["provenance"] = rejected.get("provenance", 0) + 1
            continue
        text = str(row.get("text") or "")
        accepted.append(dict(row))
        anchors.append(anchor)
    if not accepted:
        return GateOutcome("degraded", "evidence_rejected", {"accepted": 0, "returned": len(bundle.evidence)}, rejected), [], ()
    accepted_text = " ".join(str(row.get("text") or "") for row in accepted)
    missing_groups = [
        "|".join(str(token) for token in group)
        for group in required_groups
        if group and not any(str(token) in accepted_text for token in group)
    ]
    if missing_groups:
        return GateOutcome(
            "degraded", "evidence_groups_missing",
            {"accepted": len(accepted), "returned": len(bundle.evidence), "missing_groups": missing_groups}, rejected,
        ), [], ()
    return GateOutcome("passed", "evidence_verified", {"accepted": len(accepted), "returned": len(bundle.evidence)}, rejected), accepted, tuple(anchors)


def verify_citation_ids_v2(citation_ids: Any, anchors: Sequence[CitationAnchor]) -> GateOutcome:
    if not isinstance(citation_ids, list) or not citation_ids:
        return GateOutcome("failed", "citation_empty", {"accepted": 0})
    known = {anchor.chunk_id for anchor in anchors} | {anchor.evidence_id for anchor in anchors}
    values = [str(value).strip() for value in citation_ids]
    if len(set(values)) != len(values):
        return GateOutcome("failed", "citation_duplicate", {"accepted": 0})
    if any(value not in known for value in values):
        return GateOutcome("failed", "citation_unknown", {"accepted": 0})
    return GateOutcome("passed", "citation_verified", {"accepted": len(values)})


class StubHybridRetriever:
    """Deterministic controlled backend for tests; it exercises the v2 port."""
    def __init__(self, rows: Iterable[dict[str, Any]] = (), error: BaseException | None = None) -> None:
        self.rows = [dict(row) for row in rows]
        self.error = error
        self.corpus_version = "test-corpus"
        self.manifest_version = "test-manifest"

    def retrieve(self, request: RetrievalRequest, *, candidate_k: int = 50, top_n: int = 5) -> VerifiedEvidenceBundle:
        if self.error:
            raise RetrievalUnavailable(type(self.error).__name__)
        rows = self.rows[:top_n]
        if not rows:
            return VerifiedEvidenceBundle(request.request_id, RetrievalStatus.NO_EVIDENCE, reason_code="no_evidence", attempt=request.attempt, fingerprint=request.fingerprint)
        citations = tuple(anchor for row in rows if (anchor := _citation(row, request)) is not None)
        if len(citations) != len(rows):
            return VerifiedEvidenceBundle(request.request_id, RetrievalStatus.DEGRADED, (), citations, "evidence_provenance_incomplete", request.attempt, request.fingerprint)
        return VerifiedEvidenceBundle(request.request_id, RetrievalStatus.PASSED, tuple(rows), citations, "stub_passed", request.attempt, request.fingerprint)
