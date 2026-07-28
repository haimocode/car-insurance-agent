"""Build deterministic, blinded packets for real independent agent review.

The script only selects, blinds and validates examples.  It never infers a
semantic relevance label.  Labels remain the responsibility of independent
review agents and an adjudicator.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import random
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
DEFAULT_SEED = 20260727
FORBIDDEN_BLIND_KEYS = {
    "label", "label_a", "label_b", "relevance", "rank", "score", "target",
    "targets", "seed", "selection_reasons", "inclusion_probability",
    "canonical_intent", "must_have_concepts", "gold_answer_outline",
}


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows), encoding="utf-8")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def largest_remainder_quotas(counts: dict[str, int], total: int) -> dict[str, int]:
    population = sum(counts.values())
    exact = {key: total * value / population for key, value in counts.items()}
    quotas = {key: min(counts[key], math.floor(value)) for key, value in exact.items()}
    remaining = total - sum(quotas.values())
    for key in sorted(counts, key=lambda item: (exact[item] - quotas[item], counts[item], item), reverse=True):
        if remaining <= 0:
            break
        if quotas[key] < counts[key]:
            quotas[key] += 1
            remaining -= 1
    return quotas


def build(seed: int, zero_sample: int, batch_size: int, out_dir: Path) -> dict[str, Any]:
    queries = {row["query_id"]: row for row in read_jsonl(FIXTURES / "rag_queries_500_q2.jsonl")}
    chunks = {row["id"]: row for row in read_jsonl(ROOT / "knowledge-base/generated/chunks-v500.jsonl")}
    qrels = {(row["query_id"], row["chunk_id"]): row for row in read_jsonl(FIXTURES / "rag_qrels_500_q2_full.jsonl.gz")}
    top5 = {(row["query_id"], row["chunk_id"]) for row in read_jsonl(FIXTURES / "rag_judgment_pool_v500_q2_20260725.jsonl")}
    universe: dict[tuple[str, str], dict[str, Any]] = {}

    def include(key: tuple[str, str], reason: str, probability: float) -> None:
        row = universe.setdefault(key, {"selection_reasons": [], "inclusion_probability": probability})
        row["selection_reasons"].append(reason)
        row["inclusion_probability"] = max(float(row["inclusion_probability"]), probability)

    for key, row in qrels.items():
        if int(row["relevance"]) > 0:
            include(key, "all_rule_assisted_nonzero", 1.0)
        if row.get("label_a") != row.get("label_b"):
            include(key, "all_legacy_a_b_disagreements", 1.0)
    for key in top5:
        include(key, "all_production_top5", 1.0)

    excluded = set(universe)
    zero_by_category: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for key, row in qrels.items():
        if int(row["relevance"]) == 0 and key not in excluded:
            zero_by_category[str(queries[key[0]].get("category", "unspecified"))].append(key)
    counts = {category: len(items) for category, items in zero_by_category.items()}
    actual_zero_sample = min(zero_sample, sum(counts.values()))
    quotas = largest_remainder_quotas(counts, actual_zero_sample)
    rng = random.Random(seed)
    for category in sorted(zero_by_category):
        population = sorted(zero_by_category[category])
        quota = quotas[category]
        probability = quota / len(population) if population else 0.0
        for key in rng.sample(population, quota):
            include(key, f"stratified_rule_assisted_zero:{category}", probability)

    selected: list[dict[str, Any]] = []
    for query_id, chunk_id in sorted(universe):
        metadata = universe[(query_id, chunk_id)]
        opaque = hashlib.sha256(f"rag500-review-v1|{query_id}|{chunk_id}".encode()).hexdigest()[:20]
        selected.append({
            "pair_id": f"PAIR-{opaque}", "query_id": query_id, "chunk_id": chunk_id,
            "category": queries[query_id].get("category"), "split": queries[query_id].get("split"),
            "selection_reasons": sorted(metadata["selection_reasons"]),
            "inclusion_probability": round(float(metadata["inclusion_probability"]), 8),
        })
    selected.sort(key=lambda row: hashlib.sha256(f"{seed}|{row['pair_id']}".encode()).hexdigest())
    # Put a deterministic coverage-oriented pilot batch first.  This changes
    # review order only, never the selected population or inclusion weights.
    pilot: list[dict[str, Any]] = []
    used: set[str] = set()

    def take(predicate: Any, count: int) -> None:
        for row in selected:
            if len([item for item in pilot if predicate(item)]) >= count:
                break
            if row["pair_id"] not in used and predicate(row):
                pilot.append(row)
                used.add(row["pair_id"])

    take(lambda row: "all_legacy_a_b_disagreements" in row["selection_reasons"], 5)
    take(lambda row: "all_rule_assisted_nonzero" in row["selection_reasons"], 7)
    take(lambda row: "all_production_top5" in row["selection_reasons"], 7)
    for category in sorted(zero_by_category):
        take(lambda row, category=category: f"stratified_rule_assisted_zero:{category}" in row["selection_reasons"], 1)
    take(lambda row: any(reason.startswith("stratified_rule_assisted_zero:") for reason in row["selection_reasons"]), 8)
    selected = (pilot + [row for row in selected if row["pair_id"] not in used])

    blind_rows: list[dict[str, Any]] = []
    for item in selected:
        query = queries[item["query_id"]]
        chunk = chunks[item["chunk_id"]]
        blind_rows.append({
            "schema_version": 1,
            "pair_id": item["pair_id"],
            "query_text": query["query"],
            "query_category": query.get("category"),
            "answerability_type": query.get("answerability_type"),
            "candidate_text": chunk["text"],
            "candidate_source_path": chunk.get("source_path"),
        })
    leaked = sorted({key for row in blind_rows for key in row if key in FORBIDDEN_BLIND_KEYS})
    if leaked:
        raise RuntimeError(f"blind packet leaked forbidden keys: {leaked}")

    out_dir.mkdir(parents=True, exist_ok=True)
    selection_path = out_dir / "rag500-agent-review-selection.jsonl"
    write_jsonl(selection_path, selected)
    batch_paths: list[Path] = []
    # Keep every batch within 25..50, including the tail, by distributing the
    # remainder over earlier batches rather than emitting a tiny last packet.
    first_size = batch_size
    remaining = len(blind_rows) - first_size
    tail_count = max(1, remaining // batch_size) if remaining else 0
    base_size, extra = divmod(remaining, tail_count) if tail_count else (0, 0)
    offset = 0
    sizes = [first_size] + [base_size + int(index < extra) for index in range(tail_count)]
    for batch_index, size in enumerate(sizes):
        if not 25 <= size <= 50:
            raise RuntimeError(f"cannot partition {len(blind_rows)} rows into 25..50-sized batches")
        batch_path = out_dir / f"rag500-agent-review-batch-{batch_index + 1:03d}-blind.jsonl"
        write_jsonl(batch_path, blind_rows[offset:offset + size])
        batch_paths.append(batch_path)
        offset += size
    manifest = {
        "schema_version": 1,
        "status": "incomplete",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "selection_seed": seed,
        "batch_size": batch_size,
        "selected_pairs": len(selected),
        "selection_reason_counts": dict(Counter(reason for row in selected for reason in row["selection_reasons"])),
        "zero_population_by_category": counts,
        "zero_sample_quota_by_category": quotas,
        "selection_file": selection_path.name,
        "selection_sha256": sha256(selection_path),
        "blind_batches": [{"file": path.name, "rows": len(read_jsonl(path)), "sha256": sha256(path)} for path in batch_paths],
        "provenance": "selection/blinding only; semantic judgments require real independent agents",
    }
    manifest_path = out_dir / "rag500-agent-review-manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--zero-sample", type=int, default=2400)
    parser.add_argument("--batch-size", type=int, choices=range(25, 51), default=25)
    parser.add_argument("--out-dir", type=Path, default=FIXTURES / "agent_review")
    args = parser.parse_args()
    print(json.dumps(build(args.seed, args.zero_sample, args.batch_size, args.out_dir), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
