"""Auditable corpus profiling and immutable collection naming.

This module intentionally uses only the standard library so Gate 0 validation can
run before embedding or Milvus are available.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Any, Iterable


MANIFEST_REQUIRED = {
    "source_id", "title", "publisher", "document_no", "official_url",
    "published_at", "effective_from", "status", "jurisdiction",
    "retrieved_at", "reviewer", "local_path", "sha256", "download_url",
    "source_snapshot_sha256", "transform_type",
}
ACTIVE_STATUSES = {"effective", "trial_effective", "industry_reference"}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_source_manifest(path: Path, root: Path) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    sources = payload.get("sources") if isinstance(payload, dict) else None
    if not isinstance(sources, list):
        raise ValueError("source manifest must contain a sources array")
    indexed: dict[str, dict[str, Any]] = {}
    errors: list[dict[str, Any]] = []
    for offset, source in enumerate(sources):
        if not isinstance(source, dict):
            errors.append({"index": offset, "error": "source_not_object"})
            continue
        missing = sorted(MANIFEST_REQUIRED - set(source))
        if missing:
            errors.append({"index": offset, "source_id": source.get("source_id"), "missing": missing})
            continue
        source_id = str(source["source_id"])
        if source_id in indexed:
            errors.append({"source_id": source_id, "error": "duplicate_source_id"})
            continue
        local_path = root / str(source["local_path"])
        if not local_path.is_file():
            errors.append({"source_id": source_id, "error": "local_file_missing"})
        elif sha256_file(local_path) != str(source["sha256"]):
            errors.append({"source_id": source_id, "error": "sha256_mismatch"})
        if source.get("status") not in ACTIVE_STATUSES:
            errors.append({"source_id": source_id, "error": "not_active", "status": source.get("status")})
        if not str(source.get("official_url", "")).startswith("https://"):
            errors.append({"source_id": source_id, "error": "official_url_not_https"})
        indexed[source_id] = source
    return indexed, errors


def validate_chunk_sources(chunks: Iterable[Any], sources: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Bind every publishable chunk to the verified file declared by its source id."""
    errors: list[dict[str, Any]] = []
    for chunk in chunks:
        source_id = str(chunk.metadata.get("source_id") or "").strip()
        status = str(chunk.metadata.get("status") or "").strip().lower()
        if status in ACTIVE_STATUSES and not source_id:
            errors.append({"chunk_id": chunk.id, "error": "effective_source_id_missing"})
            continue
        if not source_id:
            continue
        source = sources.get(source_id)
        if source is None:
            errors.append({"chunk_id": chunk.id, "source_id": source_id, "error": "source_id_not_in_manifest"})
            continue
        declared_path = Path(str(source["local_path"])).as_posix()
        actual_path = Path(str(chunk.source_path)).as_posix()
        if actual_path != declared_path:
            errors.append({
                "chunk_id": chunk.id,
                "source_id": source_id,
                "error": "source_path_mismatch",
                "actual": actual_path,
                "declared": declared_path,
            })
    return errors


def normalized_text(value: str) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", value.lower())


def ngrams(value: str, size: int = 5) -> set[str]:
    normalized = normalized_text(value)
    if len(normalized) <= size:
        return {normalized} if normalized else set()
    return {normalized[index:index + size] for index in range(len(normalized) - size + 1)}


def duplicate_report(chunks: Iterable[Any], threshold: float = 0.92) -> dict[str, Any]:
    rows = list(chunks)
    exact: list[dict[str, str]] = []
    near: list[dict[str, Any]] = []
    seen: dict[str, Any] = {}
    signatures: list[tuple[Any, set[str]]] = []
    for chunk in rows:
        normalized = normalized_text(chunk.text)
        digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        if digest in seen:
            exact.append({"left": seen[digest].id, "right": chunk.id})
        else:
            seen[digest] = chunk
        grams = ngrams(chunk.text)
        # Length bucketing makes the quadratic check practical at the planned
        # 500/1000/2000 corpus gates without weakening the declared threshold.
        for prior, prior_grams in signatures:
            ratio = len(grams) / max(1, len(prior_grams))
            if ratio < threshold or ratio > 1 / threshold:
                continue
            union = grams | prior_grams
            score = len(grams & prior_grams) / len(union) if union else 1.0
            if score >= threshold and normalized_text(prior.text) != normalized:
                near.append({"left": prior.id, "right": chunk.id, "jaccard_5gram": round(score, 6)})
        signatures.append((chunk, grams))
    return {"threshold": threshold, "exact_duplicates": exact, "near_duplicates": near}


def corpus_manifest(
    chunks: list[Any], *, corpus_version: str, source_manifest_sha256: str, schema_version: int = 1,
) -> dict[str, Any]:
    rows = []
    for chunk in sorted(chunks, key=lambda item: item.id):
        rows.append({
            "chunk_id": chunk.id,
            "source_path": chunk.source_path,
            "chunk_index": chunk.chunk_index,
            "text_sha256": hashlib.sha256(chunk.text.encode("utf-8")).hexdigest(),
            "source_id": chunk.metadata.get("source_id", "internal-existing"),
        })
    identity: Any = rows if schema_version == 1 else {"schema_version": schema_version, "chunks": rows}
    canonical = json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    chunk_manifest_sha256 = hashlib.sha256(canonical).hexdigest()
    distribution = Counter(str(item.metadata.get("knowledge_type", "unknown")) for item in chunks)
    return {
        "schema_version": schema_version,
        "corpus_version": corpus_version,
        "chunk_count": len(chunks),
        "chunk_manifest_sha256": chunk_manifest_sha256,
        "source_manifest_sha256": source_manifest_sha256,
        "collection_name": immutable_collection_name(corpus_version, chunk_manifest_sha256),
        "knowledge_type_distribution": dict(sorted(distribution.items())),
        "chunks": rows,
    }


def immutable_collection_name(corpus_version: str, chunk_manifest_sha256: str) -> str:
    safe_version = re.sub(r"[^a-zA-Z0-9_]+", "_", corpus_version).strip("_").lower()
    return f"insurance_knowledge_chunks_{safe_version}_{chunk_manifest_sha256[:12]}"


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
