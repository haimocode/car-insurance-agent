"""可复现的 Milvus 两阶段检索评测。

黄金集用 source_path 做相关性判定，避免把模型生成答案的主观评分误记为召回率。
退出码 0 表示所有查询均完成；退出码 2 表示基础设施或模型不可用，报告仍写出。
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path
from statistics import median
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from services.rag.retriever import TwoStageRetriever


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def percentile(values: list[float], ratio: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, math.ceil(len(ordered) * ratio) - 1))]


def dcg(relevances: list[int]) -> float:
    return sum(rel / math.log2(index + 2) for index, rel in enumerate(relevances))


def evaluate_case(retriever: TwoStageRetriever, case: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    rows = retriever.retrieve(
        case["query"], business_type=case.get("business_type", "quote"),
        carrier=case.get("carrier"), field_name=case.get("field_name"),
        candidate_k=20, top_n=20,
    )
    elapsed_ms = (time.perf_counter() - started) * 1000
    expected = set(case["expected_source_paths"])
    relevant_set = set(case.get("relevant_source_paths", []))
    has_complete_relevant_set = bool(case.get("relevant_set_complete", False) and relevant_set)
    paths = [str(row.get("source_path") or "") for row in rows]
    relevant = [int(path in (relevant_set if has_complete_relevant_set else expected)) for path in paths]
    first_rank = next((index + 1 for index, flag in enumerate(relevant[:5]) if flag), None)
    requested_carrier = case.get("carrier")
    bad_carrier_rows = []
    if requested_carrier:
        for row in rows:
            actual = str((row.get("metadata") or {}).get("carrier", "common"))
            if actual not in {"common", requested_carrier}:
                bad_carrier_rows.append({"source_path": row.get("source_path"), "carrier": actual})
    result = {
        "schema_version": 2, "case_id": case["case_id"], "elapsed_ms": round(elapsed_ms, 2), "returned": len(rows),
        "paths": paths, "expected_source_paths": sorted(expected), "relevant_at_5": sum(relevant[:5]),
        "relevant_at_20": sum(relevant[:20]), "hit_at_5": bool(first_rank),
        "source_hit_at_5": bool(first_rank), "source_hit_at_20": bool(any(relevant[:20])),
        "standard_recall_at_5": (round(len(set(paths[:5]) & relevant_set) / len(relevant_set), 6) if has_complete_relevant_set else None),
        "standard_recall_at_20": (round(len(set(paths[:20]) & relevant_set) / len(relevant_set), 6) if has_complete_relevant_set else None),
        "relevant_set_complete": has_complete_relevant_set,
        "reciprocal_rank_at_5": 0 if first_rank is None else round(1 / first_rank, 6),
        # Binary NDCG@5 is chunk-ranked source-path relevance; duplicate chunks can
        # contribute independently. Standard recall above is de-duplicated by source.
        "ndcg_at_5": round(dcg(relevant[:5]) / dcg(sorted(relevant[:5], reverse=True)), 6) if any(relevant[:5]) else 0,
        "ndcg_granularity": "chunk_binary_source_path",
        "timings_ms": dict(getattr(retriever, "last_timings_ms", {})),
        "filter_ok": len(rows) > 0 and not bad_carrier_rows,
        "carrier_leakage": bad_carrier_rows,
    }
    return result


def aggregate(rows: list[dict[str, Any]], total: int) -> dict[str, Any]:
    completed = len(rows)
    if not completed:
        return {"queries_total": total, "queries_completed": 0}
    values = lambda key: [float(row[key]) for row in rows]
    result = {
        "schema_version": 2, "queries_total": total, "queries_completed": completed,
        "source_hit_rate_at_5": round(sum(bool(row["source_hit_at_5"]) for row in rows) / completed, 4),
        "source_hit_rate_at_20": round(sum(bool(row["source_hit_at_20"]) for row in rows) / completed, 4),
        "mrr_at_5": round(sum(values("reciprocal_rank_at_5")) / completed, 4),
        "ndcg_at_5": round(sum(values("ndcg_at_5")) / completed, 4),
        "filter_accuracy": round(sum(bool(row["filter_ok"]) for row in rows) / completed, 4),
        "carrier_leakage_rows": sum(len(row["carrier_leakage"]) for row in rows),
        "latency_ms": {"p50": round(median(values("elapsed_ms")), 2), "p95": round(percentile(values("elapsed_ms"), .95) or 0, 2), "p99": round(percentile(values("elapsed_ms"), .99) or 0, 2)},
    }
    recall_rows = [row for row in rows if row.get("relevant_set_complete")]
    if recall_rows:
        result["standard_recall_at_5"] = round(sum(float(row["standard_recall_at_5"]) for row in recall_rows) / len(recall_rows), 4)
        result["standard_recall_at_20"] = round(sum(float(row["standard_recall_at_20"]) for row in recall_rows) / len(recall_rows), 4)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate real Milvus retrieval against JSONL gold data.")
    parser.add_argument("--gold", type=Path, default=PROJECT_ROOT / "tests/fixtures/rag_retrieval_gold.jsonl")
    parser.add_argument("--collection", default="insurance_knowledge_chunks_qa_20260718")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--validate-gold", action="store_true", help="仅校验黄金集结构和指标计算，不连接模型或 Milvus。")
    args = parser.parse_args()
    cases = load_jsonl(args.gold)
    required = {"case_id", "query", "expected_source_paths"}
    invalid = [case.get("case_id", "<missing>") for case in cases if not required.issubset(case) or not case["expected_source_paths"] or (case.get("relevant_set_complete") and not case.get("relevant_source_paths"))]
    if args.validate_gold:
        synthetic = [{
            "case_id": case["case_id"], "elapsed_ms": 1.0, "returned": 1,
            "paths": [case["expected_source_paths"][0]], "expected_source_paths": case["expected_source_paths"],
            "relevant_at_5": 1, "relevant_at_20": 1, "hit_at_5": True, "source_hit_at_5": True, "source_hit_at_20": True,
            "relevant_set_complete": False, "standard_recall_at_5": None, "standard_recall_at_20": None,
            "reciprocal_rank_at_5": 1.0, "ndcg_at_5": 1.0, "filter_ok": True, "carrier_leakage": [],
        } for case in cases]
        result = {"mode": "offline_gold_validation", "invalid_case_ids": invalid, "metrics": aggregate(synthetic, len(cases))}
        rendered = json.dumps(result, ensure_ascii=False, indent=2)
        print(rendered)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(rendered + "\n", encoding="utf-8")
        return 0 if not invalid else 2
    if invalid:
        print(json.dumps({"error": "invalid_gold_cases", "case_ids": invalid}, ensure_ascii=False))
        return 2
    retriever = TwoStageRetriever(collection=args.collection)
    reports: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for case in cases:
        try:
            reports.append(evaluate_case(retriever, case))
        except Exception as exc:  # Preserve the failure as test evidence, do not invent metrics.
            errors.append({"case_id": case["case_id"], "error_type": type(exc).__name__, "message": str(exc)[:500]})
            break
    result = {"collection": args.collection, "metrics": aggregate(reports, len(cases)), "results": reports, "errors": errors}
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    print(rendered)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    return 0 if not errors and len(reports) == len(cases) else 2


if __name__ == "__main__":
    raise SystemExit(main())
