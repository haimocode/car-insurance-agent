"""Offline rescoring of a frozen online ranking against replacement qrels."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.runners.rag_eval_runner import (
    aggregate_v3, compute_query_set_sha256, evaluate_ranked_query, load_jsonl, load_qrels,
)


MODE = "offline_rescore_of_frozen_online_ranking"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_inputs(
    queries: list[dict[str, Any]], qrels: dict[str, dict[str, dict[str, Any]]], frozen: dict[str, Any],
) -> None:
    query_ids = [str(row.get("query_id") or "") for row in queries]
    if not query_ids or any(not item for item in query_ids) or len(set(query_ids)) != len(query_ids):
        raise ValueError("query_identity_invalid")
    results = frozen.get("results")
    if not isinstance(results, list) or frozen.get("errors") not in (None, []):
        raise ValueError("frozen_ranking_incomplete")
    frozen_ids = [str(row.get("query_id") or "") for row in results if isinstance(row, dict)]
    if len(frozen_ids) != len(results) or len(set(frozen_ids)) != len(frozen_ids) or set(frozen_ids) != set(query_ids):
        raise ValueError("query_ranking_identity_mismatch")
    if set(qrels) != set(query_ids):
        raise ValueError("query_qrel_identity_mismatch")

    declared_hashes = {str(row.get("query_set_sha256") or "") for row in queries}
    if len(declared_hashes) != 1 or "" in declared_hashes or compute_query_set_sha256(queries) not in declared_hashes:
        raise ValueError("query_set_hash_mismatch")
    query_hash = next(iter(declared_hashes))
    chunk_universe: set[str] | None = None
    query_by_id = {str(row["query_id"]): row for row in queries}
    for query_id in query_ids:
        rows = qrels[query_id]
        if not rows:
            raise ValueError(f"incomplete_qrels:{query_id}")
        if chunk_universe is None:
            chunk_universe = set(rows)
        if set(rows) != chunk_universe:
            raise ValueError(f"incomplete_qrels:{query_id}")
        query = query_by_id[query_id]
        for chunk_id, row in rows.items():
            if row.get("relevance") not in {0, 1, 2} or not row.get("adjudicated"):
                raise ValueError(f"incomplete_qrels:{query_id}/{chunk_id}")
            if not row.get("relevant_set_complete") or not row.get("ideal_relevance_complete"):
                raise ValueError(f"incomplete_qrels:{query_id}/{chunk_id}")
            if row.get("query_set_sha256") != query_hash:
                raise ValueError(f"qrel_query_hash_mismatch:{query_id}/{chunk_id}")
            for field in ("corpus_version", "chunk_manifest_sha256"):
                if row.get(field) != query.get(field):
                    raise ValueError(f"qrel_corpus_binding_mismatch:{query_id}/{chunk_id}")

    for result in results:
        query_id = str(result["query_id"])
        ids, sources = result.get("ranked_chunk_ids"), result.get("ranked_source_paths")
        if not isinstance(ids, list) or not isinstance(sources, list) or len(ids) != len(sources):
            raise ValueError(f"ranking_identity_invalid:{query_id}")
        normalized_ids = list(map(str, ids))
        if len(normalized_ids) != int(result.get("returned", len(normalized_ids))) or len(set(normalized_ids)) != len(normalized_ids):
            raise ValueError(f"ranking_count_invalid:{query_id}")
        if any(not chunk_id or chunk_id not in qrels[query_id] for chunk_id in normalized_ids) or any(not str(source) for source in sources):
            raise ValueError(f"ranking_identity_invalid:{query_id}")


def rescore(
    queries: list[dict[str, Any]], qrels: dict[str, dict[str, dict[str, Any]]], frozen: dict[str, Any],
    *, frozen_sha256: str, qrels_sha256: str, bootstrap_samples: int = 10_000,
    bootstrap_seed: int = 20260727,
) -> dict[str, Any]:
    validate_inputs(queries, qrels, frozen)
    frozen_by_id = {str(row["query_id"]): row for row in frozen["results"]}
    reports = []
    for query in queries:
        query_id = str(query["query_id"])
        original = frozen_by_id[query_id]
        rows = [
            {"chunk_id": str(chunk_id), "id": str(chunk_id), "source_path": str(source), "rank": rank}
            for rank, (chunk_id, source) in enumerate(
                zip(original["ranked_chunk_ids"], original["ranked_source_paths"]), start=1,
            )
        ]
        reports.append(evaluate_ranked_query(
            query, rows, qrels[query_id], elapsed_ms=float(original.get("elapsed_ms", 0.0)),
            profile=str(original.get("profile") or frozen.get("profile") or "production-parity"),
        ))
    return {
        "schema_version": 4, "mode": MODE,
        "collection": frozen.get("collection"), "profile": frozen.get("profile"),
        "retrieval_binding": frozen.get("evaluation_binding") or {
            "collection": frozen.get("collection"), "profile": frozen.get("profile"),
        },
        "frozen_ranking_sha256": frozen_sha256, "replacement_qrels_sha256": qrels_sha256,
        "metrics": aggregate_v3(
            reports, len(queries), bootstrap_samples=max(2000, bootstrap_samples), bootstrap_seed=bootstrap_seed,
        ),
        "results": reports, "errors": [],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--queries", type=Path, required=True)
    parser.add_argument("--qrels", type=Path, required=True)
    parser.add_argument("--frozen-result", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--bootstrap-samples", type=int, default=10_000)
    parser.add_argument("--bootstrap-seed", type=int, default=20260727)
    args = parser.parse_args()
    if args.output.resolve() == args.frozen_result.resolve():
        raise SystemExit("output must be a new file")
    frozen = json.loads(args.frozen_result.read_text(encoding="utf-8"))
    payload = rescore(
        load_jsonl(args.queries), load_qrels(args.qrels), frozen,
        frozen_sha256=digest(args.frozen_result), qrels_sha256=digest(args.qrels),
        bootstrap_samples=args.bootstrap_samples, bootstrap_seed=args.bootstrap_seed,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary_name = tempfile.mkstemp(prefix=f".{args.output.name}.", suffix=".tmp", dir=args.output.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_name, args.output)
    finally:
        if os.path.exists(temporary_name):
            os.unlink(temporary_name)
    print(json.dumps({"status": "complete", "mode": MODE, "output": str(args.output)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
