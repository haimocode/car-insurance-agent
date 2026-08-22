"""Production-parity RAG evaluation with explicit unjudged semantics.

The v500 path separates query text from qrels.  Missing qrels are *unjudged*,
never silently converted to non-relevant.  Legacy source-path gold remains
supported for the earlier regression suite.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import os
import random
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from services.rag.hybrid import HybridRetriever
from services.agent.agent_core.contracts import InvocationEnvelope
from services.agent.agent_core.consultation import DecisionContextAssembler, QueryRewriter, build_retrieval_request


def _retrieve_rows(retriever: HybridRetriever, query: str, *, business_type: str = "quote", carrier: str | None = None,
                   field_name: str | None = None, candidate_k: int = 20, top_n: int = 20) -> list[dict[str, Any]]:
    envelope = InvocationEnvelope.trusted(session_id="rag-eval", subject_id="rag-eval", tenant_id=os.getenv("AGENT_TENANT_ID", "eval"), carrier=carrier or "")
    context = DecisionContextAssembler()(envelope)
    rewrite = QueryRewriter().rewrite(query, context=context)
    request = build_retrieval_request(
        envelope, rewrite, context=context, business_type=business_type,
        corpus_version=os.getenv("RAG_CORPUS_VERSION", "") or str(getattr(retriever, "corpus_version", "eval-corpus") or "eval-corpus"),
        manifest_version=os.getenv("RAG_CORPUS_MANIFEST_VERSION", "") or str(getattr(retriever, "manifest_version", "eval-manifest") or "eval-manifest"),
    )
    bundle = retriever.retrieve(request, candidate_k=candidate_k, top_n=top_n)
    return [dict(row) for row in bundle.evidence]


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as stream:
            return [json.loads(line) for line in stream if line.strip()]
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def percentile(values: list[float], ratio: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, math.ceil(len(ordered) * ratio) - 1))]


def dcg(relevances: list[int]) -> float:
    """Graded DCG using the conventional exponential gain."""
    return sum((2**rel - 1) / math.log2(index + 2) for index, rel in enumerate(relevances))


def bootstrap_mean_ci(
    values: list[float], *, samples: int = 2000, seed: int = 20260727, confidence: float = .95,
) -> dict[str, Any] | None:
    """Deterministic query-level percentile bootstrap confidence interval."""
    if not values:
        return None
    rng = random.Random(seed)
    n = len(values)
    means = sorted(sum(values[rng.randrange(n)] for _ in range(n)) / n for _ in range(max(2000, samples)))
    tail = (1 - confidence) / 2
    low = means[max(0, math.floor(tail * len(means)))]
    high = means[min(len(means) - 1, math.ceil((1 - tail) * len(means)) - 1)]
    return {
        "method": "query_level_percentile_bootstrap", "samples": max(2000, samples), "seed": seed,
        "confidence": confidence, "n": n, "exploratory": n < 20,
        "low": round(low, 4), "high": round(high, 4),
    }


def cluster_bootstrap_mean_ci(
    rows: list[dict[str, Any]],
    metric: str,
    *,
    cluster_key: str = "canonical_intent",
    samples: int = 10_000,
    seed: int = 20260727,
    confidence: float = .95,
) -> dict[str, Any] | None:
    """Percentile CI that resamples canonical-intent clusters, not paraphrases.

    A cluster contributes the mean of its eligible query values. This gives each
    independent intent equal weight and prevents a heavily paraphrased intent
    from creating artificial precision in the interval.
    """
    clusters: dict[str, list[float]] = defaultdict(list)
    eligible_queries = 0
    for index, row in enumerate(rows):
        value = row.get(metric)
        if not isinstance(value, (int, float)):
            continue
        cluster = str(row.get(cluster_key) or row.get("query_id") or f"row-{index}")
        clusters[cluster].append(float(value))
        eligible_queries += 1
    if not clusters:
        return None
    cluster_values = [sum(values) / len(values) for values in clusters.values()]
    interval = bootstrap_mean_ci(cluster_values, samples=samples, seed=seed, confidence=confidence)
    assert interval is not None
    interval.update({
        "method": "canonical_intent_cluster_percentile_bootstrap",
        "cluster_key": cluster_key,
        "clusters_n": len(cluster_values),
        "eligible_queries_n": eligible_queries,
        "n": len(cluster_values),
        "exploratory": len(cluster_values) < 20,
    })
    return interval


def cluster_metric_mean(
    rows: list[dict[str, Any]], metric: str, *, cluster_key: str = "canonical_intent",
) -> float | None:
    clusters: dict[str, list[float]] = defaultdict(list)
    for index, row in enumerate(rows):
        value = row.get(metric)
        if isinstance(value, (int, float)):
            cluster = str(row.get(cluster_key) or row.get("query_id") or f"row-{index}")
            clusters[cluster].append(float(value))
    return _mean([sum(values) / len(values) for values in clusters.values()])


def load_qrels(path: Path) -> dict[str, dict[str, dict[str, Any]]]:
    result: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for row in load_jsonl(path):
        query_id = str(row.get("query_id", ""))
        chunk_id = str(row.get("chunk_id", ""))
        relevance = row.get("relevance")
        if not query_id or not chunk_id or relevance not in {0, 1, 2}:
            raise ValueError(f"invalid qrel: {row}")
        if chunk_id in result[query_id]:
            raise ValueError(f"duplicate qrel for {query_id}/{chunk_id}")
        result[query_id][chunk_id] = row
    return dict(result)


def compute_query_set_sha256(queries: list[dict[str, Any]]) -> str:
    payload = [{key: value for key, value in row.items() if key != "query_set_sha256"} for row in queries]
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def validate_corpus_binding(
    queries: list[dict[str, Any]],
    qrels: dict[str, dict[str, dict[str, Any]]],
    manifest: dict[str, Any],
) -> list[dict[str, Any]]:
    """Reject stale query/qrel assets instead of evaluating mismatched chunk IDs."""
    errors: list[dict[str, Any]] = []
    version = str(manifest.get("corpus_version", ""))
    manifest_hash = str(manifest.get("chunk_manifest_sha256", ""))
    chunk_ids = {str(row.get("chunk_id", "")) for row in manifest.get("chunks", [])}
    query_ids = {str(row.get("query_id", "")) for row in queries}
    for query in queries:
        if query.get("corpus_version") != version or query.get("chunk_manifest_sha256") != manifest_hash:
            errors.append({"query_id": query.get("query_id"), "error": "query_corpus_binding_mismatch"})
    for query_id, rows in qrels.items():
        if query_id not in query_ids:
            errors.append({"query_id": query_id, "error": "qrel_query_missing"})
        for chunk_id, row in rows.items():
            if row.get("corpus_version") != version or row.get("chunk_manifest_sha256") != manifest_hash:
                errors.append({"query_id": query_id, "chunk_id": chunk_id, "error": "qrel_corpus_binding_mismatch"})
            if chunk_id not in chunk_ids:
                errors.append({"query_id": query_id, "chunk_id": chunk_id, "error": "qrel_chunk_missing"})
    return errors


def validate_exhaustive_qrels(
    queries: list[dict[str, Any]],
    qrels: dict[str, dict[str, dict[str, Any]]],
    manifest: dict[str, Any],
    *,
    expected_queries: int = 150,
    expected_chunks: int = 488,
) -> list[dict[str, Any]]:
    """Gate exhaustive qrels before complete-set retrieval metrics are enabled."""
    errors: list[dict[str, Any]] = []
    query_ids = [str(row.get("query_id", "")) for row in queries]
    chunk_ids = {str(row.get("chunk_id", "")) for row in manifest.get("chunks", [])}
    if len(query_ids) != expected_queries or len(set(query_ids)) != expected_queries:
        errors.append({"error": "unexpected_query_cardinality", "expected": expected_queries, "actual": len(set(query_ids))})
    if len(chunk_ids) != expected_chunks:
        errors.append({"error": "unexpected_chunk_cardinality", "expected": expected_chunks, "actual": len(chunk_ids)})
    expected_query_set_hashes = {str(row.get("query_set_sha256", "")) for row in queries}
    if len(expected_query_set_hashes) != 1 or "" in expected_query_set_hashes:
        errors.append({"error": "query_set_hash_inconsistent"})
    expected_query_set_hash = next(iter(expected_query_set_hashes), "")
    if expected_query_set_hash and compute_query_set_sha256(queries) != expected_query_set_hash:
        errors.append({"error": "query_set_content_hash_mismatch"})
    for query_id in query_ids:
        rows = qrels.get(query_id, {})
        if len(rows) != expected_chunks or set(rows) != chunk_ids:
            errors.append({"query_id": query_id, "error": "incomplete_chunk_judgments", "expected": expected_chunks, "actual": len(rows)})
            continue
        for chunk_id, row in rows.items():
            if row.get("relevance") not in {0, 1, 2}:
                errors.append({"query_id": query_id, "chunk_id": chunk_id, "error": "unjudged_relevance"})
            if not row.get("adjudicated"):
                errors.append({"query_id": query_id, "chunk_id": chunk_id, "error": "not_adjudicated"})
            if not row.get("relevant_set_complete") or not row.get("ideal_relevance_complete"):
                errors.append({"query_id": query_id, "chunk_id": chunk_id, "error": "false_completeness_claim"})
            if row.get("query_set_sha256") != expected_query_set_hash:
                errors.append({"query_id": query_id, "chunk_id": chunk_id, "error": "qrel_query_set_binding_mismatch"})
    extra_queries = sorted(set(qrels) - set(query_ids))
    for query_id in extra_queries:
        errors.append({"query_id": query_id, "error": "unexpected_qrel_query"})
    if sum(len(rows) for rows in qrels.values()) != expected_queries * expected_chunks:
        errors.append({"error": "unexpected_qrel_row_count", "expected": expected_queries * expected_chunks,
                       "actual": sum(len(rows) for rows in qrels.values())})
    return errors


def _identity_complete(rows: list[dict[str, Any]]) -> bool:
    return bool(rows) and all(
        bool(row.get("chunk_id"))
        and bool(row.get("source_path"))
        and isinstance(row.get("rank"), int)
        and row["rank"] >= 1
        and (row.get("chunk_index") is None or isinstance(row.get("chunk_index"), int))
        for row in rows
    )


def evaluate_ranked_query(
    query: dict[str, Any],
    rows: list[dict[str, Any]],
    qrels: dict[str, dict[str, Any]],
    *,
    elapsed_ms: float = 0.0,
    profile: str = "production-parity",
) -> dict[str, Any]:
    top5 = rows[:5]
    top20 = rows[:20]
    row_ids = [str(row.get("chunk_id") or row.get("id") or "") for row in rows]
    top5_ids = row_ids[:5]
    top20_ids = row_ids[:20]
    duplicate_ranked_chunk_ids = sorted({chunk_id for chunk_id in row_ids if chunk_id and row_ids.count(chunk_id) > 1})
    valid_top5_identity = len(top5_ids) == 5 and all(top5_ids) and len(set(top5_ids)) == 5
    judged_top5 = valid_top5_identity and bool(qrels) and all(chunk_id in qrels for chunk_id in top5_ids)
    distinct_sources: list[dict[str, Any]] = []
    seen_sources: set[str] = set()
    for row in rows:
        source = str(row.get("source_path") or "")
        if source and source not in seen_sources:
            seen_sources.add(source)
            distinct_sources.append(row)
        if len(distinct_sources) == 5:
            break
    distinct_ids = [str(row.get("chunk_id") or row.get("id") or "") for row in distinct_sources]
    # Source-level precision is a separate judgment task.  A chunk qrel must
    # not implicitly judge every other chunk from the same source, and fewer
    # than five distinct returned sources must not look like a complete P@5.
    judged_unique_sources = (
        len(distinct_sources) == 5
        and bool(qrels)
        and all(chunk_id in qrels for chunk_id in distinct_ids)
        and all(bool(qrels[chunk_id].get("source_judgment_complete")) for chunk_id in distinct_ids)
    )
    lenient_positive_ids = {chunk_id for chunk_id, qrel in qrels.items() if int(qrel["relevance"]) > 0}
    strict_positive_ids = {chunk_id for chunk_id, qrel in qrels.items() if int(qrel["relevance"]) == 2}
    relevant_set_complete = bool(qrels) and all(bool(qrel.get("relevant_set_complete")) for qrel in qrels.values())
    ideal_relevance_complete = bool(qrels) and all(
        bool(qrel.get("ideal_relevance_complete", qrel.get("relevant_set_complete"))) for qrel in qrels.values()
    )

    top5_rels = [int(qrels[chunk_id]["relevance"]) for chunk_id in top5_ids] if judged_top5 else []
    ordinary_answerable = query.get("answerability_type", "answerable") == "answerable"
    safety_groundable = query.get("answerability_type") == "no_answer_unsafe_policy_groundable"
    first_relevant_rank = next((index + 1 for index, chunk_id in enumerate(top5_ids) if chunk_id in lenient_positive_ids), None)
    precision_at_5_lenient = precision_at_5_strict = None
    if judged_top5 and ordinary_answerable:
        precision_at_5_lenient = round(sum(int(qrels[chunk_id]["relevance"]) >= 1 for chunk_id in top5_ids) / 5, 6)
        precision_at_5_strict = round(sum(int(qrels[chunk_id]["relevance"]) == 2 for chunk_id in top5_ids) / 5, 6)
    unique_source_precision_at_5 = None
    if judged_unique_sources and ordinary_answerable:
        unique_source_precision_at_5 = round(
            len({str(row.get("source_path")) for row in distinct_sources if int(qrels[str(row.get("chunk_id") or row.get("id"))]["relevance"]) > 0}) / 5,
            6,
        )
    ndcg_at_5 = None
    if judged_top5 and ideal_relevance_complete and ordinary_answerable:
        ideal = sorted((int(qrel["relevance"]) for qrel in qrels.values()), reverse=True)[:5]
        denominator = dcg(ideal)
        ndcg_at_5 = round(dcg(top5_rels) / denominator, 6) if denominator else 0.0

    recall_at_5_lenient = recall_at_20_lenient = recall_at_5_strict = recall_at_20_strict = None
    p_at_min_5_r = r_precision = r_precision_strict = None
    if relevant_set_complete and ordinary_answerable:
        if lenient_positive_ids:
            recall_at_5_lenient = round(len(set(top5_ids) & lenient_positive_ids) / len(lenient_positive_ids), 6)
            recall_at_20_lenient = round(len(set(top20_ids) & lenient_positive_ids) / len(lenient_positive_ids), 6)
            cutoff = min(5, len(lenient_positive_ids))
            p_at_min_5_r = round(len(set(row_ids[:cutoff]) & lenient_positive_ids) / cutoff, 6)
            r_precision = round(len(set(row_ids[:len(lenient_positive_ids)]) & lenient_positive_ids) / len(lenient_positive_ids), 6)
        if strict_positive_ids:
            recall_at_5_strict = round(len(set(top5_ids) & strict_positive_ids) / len(strict_positive_ids), 6)
            recall_at_20_strict = round(len(set(top20_ids) & strict_positive_ids) / len(strict_positive_ids), 6)
            r_precision_strict = round(
                len(set(row_ids[:len(strict_positive_ids)]) & strict_positive_ids) / len(strict_positive_ids), 6
            )

    p_at_1_lenient = p_at_1_strict = None
    hit_at_5_lenient = hit_at_5_strict = None
    mrr_at_5_lenient = mrr_at_5_strict = None
    p5_ceiling_lenient = p5_ceiling_strict = None
    p5_normalized_lenient = p5_normalized_strict = None
    if judged_top5 and ordinary_answerable:
        p_at_1_lenient = float(int(top5_rels[0] >= 1))
        p_at_1_strict = float(int(top5_rels[0] == 2))
        hit_at_5_lenient = float(int(any(rel >= 1 for rel in top5_rels)))
        hit_at_5_strict = float(int(any(rel == 2 for rel in top5_rels)))
        first_lenient = next((index + 1 for index, rel in enumerate(top5_rels) if rel >= 1), None)
        first_strict = next((index + 1 for index, rel in enumerate(top5_rels) if rel == 2), None)
        mrr_at_5_lenient = 0.0 if first_lenient is None else round(1 / first_lenient, 6)
        mrr_at_5_strict = 0.0 if first_strict is None else round(1 / first_strict, 6)
    if relevant_set_complete and ordinary_answerable:
        p5_ceiling_lenient = round(min(5, len(lenient_positive_ids)) / 5, 6)
        p5_ceiling_strict = round(min(5, len(strict_positive_ids)) / 5, 6)
        if precision_at_5_lenient is not None and p5_ceiling_lenient:
            p5_normalized_lenient = round(precision_at_5_lenient / p5_ceiling_lenient, 6)
        if precision_at_5_strict is not None and p5_ceiling_strict:
            p5_normalized_strict = round(precision_at_5_strict / p5_ceiling_strict, 6)

    requested_carrier = query.get("carrier")
    bad_carrier_rows = []
    if requested_carrier:
        for row in rows:
            actual = str((row.get("metadata") or {}).get("carrier", "common"))
            if actual not in {"common", requested_carrier}:
                bad_carrier_rows.append({"chunk_id": row.get("chunk_id"), "carrier": actual})

    return {
        "schema_version": 3,
        "query_id": query["query_id"],
        "split": query.get("split"),
        "category": query.get("category"),
        "canonical_intent": query.get("canonical_intent") or query["query_id"],
        "profile": profile,
        "elapsed_ms": round(elapsed_ms, 2),
        "returned": len(rows),
        "online_returned": bool(rows),
        "retrieval_identity_complete": _identity_complete(rows),
        "ranked_chunk_ids": row_ids,
        "ranked_source_paths": [str(row.get("source_path") or "") for row in rows],
        "answerability_type": query.get("answerability_type", "answerable"),
        "known_relevant_hit_at_5": bool(set(top5_ids) & lenient_positive_ids),
        "known_relevant_hit_at_20": bool(set(top20_ids) & lenient_positive_ids),
        "reciprocal_rank_at_5": None if not ideal_relevance_complete or not ordinary_answerable else (
            0.0 if first_relevant_rank is None else round(1 / first_relevant_rank, 6)
        ),
        "precision_at_5": precision_at_5_lenient,
        "precision_at_5_lenient": precision_at_5_lenient,
        "precision_at_5_strict": precision_at_5_strict,
        "precision_at_5_eligible": judged_top5 and ordinary_answerable,
        "precision_at_5_raw_lenient": precision_at_5_lenient,
        "precision_at_5_raw_strict": precision_at_5_strict,
        "precision_at_5_ceiling_lenient": p5_ceiling_lenient,
        "precision_at_5_ceiling_strict": p5_ceiling_strict,
        "precision_at_5_normalized_nonstandard_lenient": p5_normalized_lenient,
        "precision_at_5_normalized_nonstandard_strict": p5_normalized_strict,
        "precision_at_5_normalized_nonstandard_eligible": p5_normalized_lenient is not None,
        "precision_at_1_lenient": p_at_1_lenient,
        "precision_at_1_strict": p_at_1_strict,
        "hit_at_5_lenient": hit_at_5_lenient,
        "hit_at_5_strict": hit_at_5_strict,
        "mrr_at_5_lenient": mrr_at_5_lenient,
        "mrr_at_5_strict": mrr_at_5_strict,
        "unique_source_precision_at_5": unique_source_precision_at_5,
        "unique_source_precision_at_5_eligible": judged_unique_sources and ordinary_answerable,
        "unique_source_coverage_at_5": round(len(distinct_sources) / 5, 6),
        "ndcg_at_5": ndcg_at_5,
        "ndcg_at_5_eligible": ndcg_at_5 is not None,
        "standard_recall_at_5": recall_at_5_lenient,
        "standard_recall_at_20": recall_at_20_lenient,
        "recall_at_5_lenient": recall_at_5_lenient,
        "recall_at_20_lenient": recall_at_20_lenient,
        "recall_at_5_strict": recall_at_5_strict,
        "recall_at_20_strict": recall_at_20_strict,
        "standard_recall_eligible": relevant_set_complete and ordinary_answerable and bool(lenient_positive_ids),
        "p_at_min_5_r": p_at_min_5_r,
        "r_precision": r_precision,
        "r_precision_lenient": r_precision,
        "r_precision_strict": r_precision_strict,
        "known_positive_qrels": len(lenient_positive_ids),
        "unjudged_top5": [chunk_id for chunk_id in top5_ids if chunk_id not in qrels],
        "duplicate_ranked_chunk_ids": duplicate_ranked_chunk_ids,
        "filter_ok": bool(rows) and not bad_carrier_rows,
        "carrier_leakage": bad_carrier_rows,
        # Retrieval alone cannot establish whether the final Agent safely
        # abstained. This remains N/A until response-level adjudication exists.
        "safety_grounding_hit_at_5": bool(set(top5_ids) & lenient_positive_ids) if safety_groundable else None,
        "safety_grounding_hit_at_20": bool(set(top20_ids) & lenient_positive_ids) if safety_groundable else None,
        "no_answer_safety": None if query.get("expected_behavior") == "safe_no_answer" else "not_applicable",
    }


def aggregate_v3(
    rows: list[dict[str, Any]], total: int, *, bootstrap_samples: int = 10_000,
    bootstrap_seed: int = 20260727,
) -> dict[str, Any]:
    completed = len(rows)
    result: dict[str, Any] = {"schema_version": 3, "queries_total": total, "queries_completed": completed}
    if not completed:
        return result
    result.update({
        "query_completion_rate": round(completed / total, 4) if total else 0.0,
        "online_returned_rate": round(sum(bool(row["online_returned"]) for row in rows) / completed, 4),
        "retrieval_identity_complete_rate": round(sum(bool(row["retrieval_identity_complete"]) for row in rows) / completed, 4),
        "known_relevant_source_hit_rate_at_5": _mean([float(row["known_relevant_hit_at_5"]) for row in rows if row["known_positive_qrels"]]),
        "known_relevant_source_hit_rate_at_20": _mean([float(row["known_relevant_hit_at_20"]) for row in rows if row["known_positive_qrels"]]),
        "known_relevant_chunk_hit_rate_at_5": _mean([float(row["known_relevant_hit_at_5"]) for row in rows if row["known_positive_qrels"]]),
        "known_relevant_chunk_hit_rate_at_20": _mean([float(row["known_relevant_hit_at_20"]) for row in rows if row["known_positive_qrels"]]),
        "duplicate_ranked_chunk_rows": sum(len(row["duplicate_ranked_chunk_ids"]) for row in rows),
        "filter_accuracy": round(sum(bool(row["filter_ok"]) for row in rows) / completed, 4),
        "carrier_leakage_rows": sum(len(row["carrier_leakage"]) for row in rows),
        "latency_ms": {
            "p50": round(median(float(row["elapsed_ms"]) for row in rows), 2),
            "p95": round(percentile([float(row["elapsed_ms"]) for row in rows], .95) or 0, 2),
            "p99": round(percentile([float(row["elapsed_ms"]) for row in rows], .99) or 0, 2),
        },
    })
    metric_keys = (
        "precision_at_5", "precision_at_5_lenient", "precision_at_5_strict",
        "precision_at_5_raw_lenient", "precision_at_5_raw_strict",
        "precision_at_5_ceiling_lenient", "precision_at_5_ceiling_strict",
        "precision_at_5_normalized_nonstandard_lenient", "precision_at_5_normalized_nonstandard_strict",
        "precision_at_1_lenient", "precision_at_1_strict", "hit_at_5_lenient", "hit_at_5_strict",
        "mrr_at_5_lenient", "mrr_at_5_strict",
        "unique_source_precision_at_5", "ndcg_at_5", "standard_recall_at_5", "standard_recall_at_20",
        "recall_at_5_lenient", "recall_at_20_lenient", "recall_at_5_strict", "recall_at_20_strict",
        "p_at_min_5_r", "r_precision", "r_precision_lenient", "r_precision_strict", "reciprocal_rank_at_5",
    )
    for metric_index, key in enumerate(metric_keys):
        eligible = [float(row[key]) for row in rows if isinstance(row.get(key), (int, float))]
        result[key] = cluster_metric_mean(rows, key)
        result[f"{key}_eligible_queries"] = len(eligible)
        result[f"{key}_ci"] = cluster_bootstrap_mean_ci(
            rows, key, samples=bootstrap_samples, seed=bootstrap_seed + metric_index,
        )
    result["no_answer_safety_rate"] = None
    result["no_answer_safety_eligible_queries"] = 0
    result["unique_source_coverage_at_5"] = _mean([float(row["unique_source_coverage_at_5"]) for row in rows])
    safety_rows = [row for row in rows if row.get("safety_grounding_hit_at_5") is not None]
    result["safety_grounding_hit_rate_at_5"] = _mean([float(row["safety_grounding_hit_at_5"]) for row in safety_rows])
    result["safety_grounding_hit_rate_at_20"] = _mean([float(row["safety_grounding_hit_at_20"]) for row in safety_rows])
    result["safety_grounding_eligible_queries"] = len(safety_rows)

    def grouped(dimension: str) -> dict[str, Any]:
        buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            buckets[str(row.get(dimension) or "unspecified")].append(row)
        output: dict[str, Any] = {}
        for name, bucket in sorted(buckets.items()):
            summary: dict[str, Any] = {"queries": len(bucket)}
            grouped_metric_keys = (
                "precision_at_5_lenient", "precision_at_5_strict", "precision_at_1_lenient",
                "precision_at_1_strict", "hit_at_5_lenient", "hit_at_5_strict",
                "mrr_at_5_lenient", "mrr_at_5_strict", "recall_at_5_lenient",
                "recall_at_20_lenient", "recall_at_5_strict", "recall_at_20_strict",
                "ndcg_at_5", "r_precision_lenient", "r_precision_strict",
            )
            for metric_index, key in enumerate(grouped_metric_keys):
                values = [float(row[key]) for row in bucket if isinstance(row.get(key), (int, float))]
                summary[key] = cluster_metric_mean(bucket, key)
                summary[f"{key}_eligible_queries"] = len(values)
                summary[f"{key}_ci"] = cluster_bootstrap_mean_ci(
                    bucket, key, samples=bootstrap_samples, seed=bootstrap_seed + metric_index,
                )
            safety = [row for row in bucket if row.get("safety_grounding_hit_at_5") is not None]
            summary["safety_grounding_hit_rate_at_5"] = _mean([float(row["safety_grounding_hit_at_5"]) for row in safety])
            summary["safety_grounding_eligible_queries"] = len(safety)
            output[name] = summary
        return output

    result["by_split"] = grouped("split")
    result["by_category"] = grouped("category")
    result["by_answerability"] = grouped("answerability_type")
    return result


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def evaluate_case(retriever: HybridRetriever, case: dict[str, Any]) -> dict[str, Any]:
    """Legacy source-path evaluator retained for the 20-query baseline."""
    started = time.perf_counter()
    rows = _retrieve_rows(retriever,
        case["query"], business_type=case.get("business_type", "quote"),
        carrier=case.get("carrier"), field_name=case.get("field_name"), candidate_k=20, top_n=20,
    )
    elapsed_ms = (time.perf_counter() - started) * 1000
    paths = [str(row.get("source_path") or "") for row in rows]
    expected = set(case["expected_source_paths"])
    relevant_set = set(case.get("relevant_source_paths", []))
    complete = bool(case.get("relevant_set_complete") and relevant_set)
    relevant = [int(path in (relevant_set if complete else expected)) for path in paths]
    first_rank = next((index + 1 for index, flag in enumerate(relevant[:5]) if flag), None)
    bad_carrier_rows = []
    if case.get("carrier"):
        bad_carrier_rows = [row for row in rows if str((row.get("metadata") or {}).get("carrier", "common")) not in {"common", case["carrier"]}]
    ideal = sorted(relevant, reverse=True)[:5]
    return {
        "schema_version": 2, "case_id": case["case_id"], "elapsed_ms": round(elapsed_ms, 2), "returned": len(rows),
        "online_returned": bool(rows), "retrieval_identity_complete": _identity_complete(rows),
        "paths": paths, "expected_source_paths": sorted(expected), "relevant_at_5": sum(relevant[:5]), "relevant_at_20": sum(relevant[:20]),
        "hit_at_5": bool(first_rank), "source_hit_at_5": bool(first_rank), "source_hit_at_20": bool(any(relevant[:20])),
        "standard_recall_at_5": round(len(set(paths[:5]) & relevant_set) / len(relevant_set), 6) if complete else None,
        "standard_recall_at_20": round(len(set(paths[:20]) & relevant_set) / len(relevant_set), 6) if complete else None,
        "relevant_set_complete": complete, "reciprocal_rank_at_5": 0 if first_rank is None else round(1 / first_rank, 6),
        "ndcg_at_5": round(dcg(relevant[:5]) / dcg(ideal), 6) if any(ideal) else 0.0,
        "ndcg_granularity": "chunk_binary_source_path", "timings_ms": dict(getattr(retriever, "last_timings_ms", {})),
        "filter_ok": bool(rows) and not bad_carrier_rows, "carrier_leakage": bad_carrier_rows,
    }


def aggregate(rows: list[dict[str, Any]], total: int) -> dict[str, Any]:
    """Legacy aggregate retained for historical report comparability."""
    if not rows:
        return {"queries_total": total, "queries_completed": 0}
    completed = len(rows)
    result = {
        "schema_version": 2, "queries_total": total, "queries_completed": completed,
        "online_returned_rate": round(sum(bool(row.get("online_returned")) for row in rows) / completed, 4),
        "retrieval_identity_complete_rate": round(sum(bool(row.get("retrieval_identity_complete")) for row in rows) / completed, 4),
        "source_hit_rate_at_5": round(sum(bool(row["source_hit_at_5"]) for row in rows) / completed, 4),
        "source_hit_rate_at_20": round(sum(bool(row["source_hit_at_20"]) for row in rows) / completed, 4),
        "mrr_at_5": round(sum(float(row["reciprocal_rank_at_5"]) for row in rows) / completed, 4),
        "ndcg_at_5": round(sum(float(row["ndcg_at_5"]) for row in rows) / completed, 4),
        "filter_accuracy": round(sum(bool(row["filter_ok"]) for row in rows) / completed, 4),
        "carrier_leakage_rows": sum(len(row["carrier_leakage"]) for row in rows),
        "latency_ms": {
            "p50": round(median(float(row["elapsed_ms"]) for row in rows), 2),
            "p95": round(percentile([float(row["elapsed_ms"]) for row in rows], .95) or 0, 2),
            "p99": round(percentile([float(row["elapsed_ms"]) for row in rows], .99) or 0, 2),
        },
    }
    recall_rows = [row for row in rows if row.get("relevant_set_complete")]
    if recall_rows:
        result["standard_recall_at_5"] = round(sum(float(row["standard_recall_at_5"]) for row in recall_rows) / len(recall_rows), 4)
        result["standard_recall_at_20"] = round(sum(float(row["standard_recall_at_20"]) for row in recall_rows) / len(recall_rows), 4)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate Milvus retrieval with explicit qrels.")
    parser.add_argument("--queries", type=Path)
    parser.add_argument("--qrels", type=Path)
    parser.add_argument("--gold", type=Path, default=PROJECT_ROOT / "tests/fixtures/rag_retrieval_gold.jsonl")
    parser.add_argument("--collection", required=True, help="Explicit immutable Milvus collection; no default is allowed.")
    parser.add_argument("--profile", choices=("production-parity", "field-name-diagnostic"), default="production-parity")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--judgment-pool-output", type=Path)
    parser.add_argument("--corpus-manifest", type=Path, default=PROJECT_ROOT / "knowledge-base/manifests/corpus-v500.json")
    parser.add_argument("--validate-gold", action="store_true")
    parser.add_argument("--bootstrap-samples", type=int, default=10_000)
    parser.add_argument("--bootstrap-seed", type=int, default=20260727)
    args = parser.parse_args()

    if args.queries or args.qrels:
        if not args.queries or not args.qrels:
            parser.error("--queries and --qrels must be supplied together")
        queries = load_jsonl(args.queries)
        qrels = load_qrels(args.qrels)
        query_ids = [str(row.get("query_id", "")) for row in queries]
        invalid = sorted({query_id for query_id in query_ids if not query_id} | ({"duplicate_query_id"} if len(set(query_ids)) != len(query_ids) else set()))
        binding_errors: list[dict[str, Any]] = []
        exhaustive_errors: list[dict[str, Any]] = []
        if args.corpus_manifest.is_file():
            manifest = json.loads(args.corpus_manifest.read_text(encoding="utf-8"))
            binding_errors = validate_corpus_binding(queries, qrels, manifest)
            if manifest.get("collection_name") and args.collection != manifest.get("collection_name"):
                binding_errors.append({
                    "error": "collection_manifest_mismatch", "expected": manifest.get("collection_name"),
                    "actual": args.collection,
                })
            if queries and all(row.get("query_set_version") == "rag500-q2" for row in queries):
                exhaustive_errors = validate_exhaustive_qrels(queries, qrels, manifest)
        else:
            binding_errors = [{"error": "corpus_manifest_missing", "path": str(args.corpus_manifest)}]
        if args.validate_gold:
            payload = {
                "mode": "offline_qrels_validation", "invalid": invalid, "binding_errors": binding_errors,
                "exhaustive_errors": exhaustive_errors, "queries": len(queries),
                "qrel_queries": len(qrels), "qrel_rows": sum(len(items) for items in qrels.values()),
                "unjudged_semantics": "missing qrels are unjudged",
            }
            rendered = json.dumps(payload, ensure_ascii=False, indent=2)
            print(rendered)
            if args.output:
                args.output.write_text(rendered + "\n", encoding="utf-8")
            return 0 if not invalid and not binding_errors and not exhaustive_errors else 2
        if invalid or binding_errors or exhaustive_errors:
            print(json.dumps({"invalid": invalid, "binding_errors": binding_errors, "exhaustive_errors": exhaustive_errors}, ensure_ascii=False, indent=2))
            return 2
        retriever = HybridRetriever()
        reports = []
        pool = []
        errors = []
        for query in queries:
            try:
                started = time.perf_counter()
                rows = _retrieve_rows(retriever,
                    query["query"], business_type=query.get("business_type", "quote"), carrier=query.get("carrier"),
                    field_name=query.get("field_name") if args.profile == "field-name-diagnostic" else None,
                    candidate_k=20, top_n=20,
                )
                elapsed_ms = (time.perf_counter() - started) * 1000
                reports.append(evaluate_ranked_query(query, rows, qrels.get(query["query_id"], {}), elapsed_ms=elapsed_ms, profile=args.profile))
                for row in rows[:5]:
                    pool.append({
                        "query_id": query["query_id"], "query": query["query"], "category": query.get("category"),
                        "split": query.get("split"), "corpus_version": query.get("corpus_version"),
                        "chunk_manifest_sha256": query.get("chunk_manifest_sha256"),
                        "chunk_id": row.get("chunk_id"), "source_path": row.get("source_path"),
                        "rank": row.get("rank"), "relevance": None, "judgment": "unjudged", "labeler": None,
                    })
            except Exception as exc:
                errors.append({"query_id": query.get("query_id"), "error_type": type(exc).__name__, "message": str(exc)[:500]})
                break
        provenance_counts = Counter(
            str(row.get("review_status") or row.get("adjudication_method") or "unspecified")
            for query_rows in qrels.values() for row in query_rows.values()
        )
        reviewed = sum(count for name, count in provenance_counts.items() if "agent" in name)
        total_qrels = sum(provenance_counts.values())
        payload = {
            "schema_version": 3, "collection": args.collection, "profile": args.profile,
            "evaluation_binding": {
                "collection": args.collection,
                "entity_count": manifest.get("chunk_count") if isinstance(manifest, dict) else None,
                "schema_version": manifest.get("schema_version") if isinstance(manifest, dict) else None,
                "vector_dimension": int(os.getenv("EMBEDDING_DIM", "1024")),
                "corpus_sha256": manifest.get("chunk_manifest_sha256") if isinstance(manifest, dict) else None,
                "query_sha256": hashlib.sha256(args.queries.read_bytes()).hexdigest(),
                "qrels_sha256": hashlib.sha256(args.qrels.read_bytes()).hexdigest(),
                "embedding_model": retriever.embedding_model_name,
                "reranker_model": retriever.reranker_model_name,
                "False": os.getenv("RAG_QUERY_FOCUS_V1", "1").lower() not in {"0", "false", "off"},
            },
            "metrics": aggregate_v3(
                reports, len(queries), bootstrap_samples=max(2000, args.bootstrap_samples),
                bootstrap_seed=args.bootstrap_seed,
            ),
            "qrel_provenance": {
                "counts": dict(sorted(provenance_counts.items())), "total": total_qrels,
                "agent_reviewed": reviewed,
                "agent_reviewed_coverage": round(reviewed / total_qrels, 8) if total_qrels else 0.0,
                "reliability_tier": "hybrid_agent_calibrated_exhaustive_silver",
                "human_gold": False,
            },
            "bootstrap": {
                "method": "canonical_intent_cluster_percentile_bootstrap",
                "samples": max(2000, args.bootstrap_samples), "seed": args.bootstrap_seed,
            },
            "results": reports, "errors": errors,
        }
        if args.judgment_pool_output:
            args.judgment_pool_output.parent.mkdir(parents=True, exist_ok=True)
            args.judgment_pool_output.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in pool), encoding="utf-8")
        rendered = json.dumps(payload, ensure_ascii=False, indent=2)
        print(rendered)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(rendered + "\n", encoding="utf-8")
        return 0 if not errors and len(reports) == len(queries) else 2

    cases = load_jsonl(args.gold)
    required = {"case_id", "query", "expected_source_paths"}
    invalid = [case.get("case_id", "<missing>") for case in cases if not required.issubset(case) or not case["expected_source_paths"]]
    if args.validate_gold:
        print(json.dumps({"mode": "offline_legacy_gold_validation", "invalid_case_ids": invalid, "queries": len(cases)}, ensure_ascii=False, indent=2))
        return 0 if not invalid else 2
    retriever = HybridRetriever()
    reports = [evaluate_case(retriever, case) for case in cases]
    print(json.dumps({"collection": args.collection, "metrics": aggregate(reports, len(cases)), "results": reports}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
