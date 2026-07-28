from __future__ import annotations

import unittest
from copy import deepcopy

from scripts.rescore_rag_eval import MODE, rescore, validate_inputs
from tests.runners.rag_eval_runner import compute_query_set_sha256


def fixtures():
    queries = [
        {"query_id": "q1", "split": "dev", "category": "standard", "canonical_intent": "one",
         "answerability_type": "answerable", "corpus_version": "v1", "chunk_manifest_sha256": "c" * 64},
        {"query_id": "q2", "split": "holdout", "category": "hard_negative", "canonical_intent": "two",
         "answerability_type": "answerable", "corpus_version": "v1", "chunk_manifest_sha256": "c" * 64},
    ]
    query_hash = compute_query_set_sha256(queries)
    for query in queries:
        query["query_set_sha256"] = query_hash
    chunks = [f"c{i}" for i in range(1, 6)]
    qrels = {}
    for query in queries:
        qrels[query["query_id"]] = {
            chunk_id: {
                "query_id": query["query_id"], "chunk_id": chunk_id,
                "relevance": 2 if chunk_id == "c1" else 0, "adjudicated": True,
                "relevant_set_complete": True, "ideal_relevance_complete": True,
                "query_set_sha256": query_hash, "corpus_version": "v1",
                "chunk_manifest_sha256": "c" * 64,
            } for chunk_id in chunks
        }
    results = [
        {"query_id": query["query_id"], "profile": "production-parity", "elapsed_ms": 123.45,
         "returned": 5, "ranked_chunk_ids": chunks, "ranked_source_paths": [f"kb/{item}.md" for item in chunks]}
        for query in queries
    ]
    frozen = {"collection": "immutable-v1", "profile": "production-parity",
              "evaluation_binding": {"collection": "immutable-v1", "corpus_sha256": "c" * 64},
              "results": results, "errors": []}
    return queries, qrels, frozen


class RescoreRagEvalTests(unittest.TestCase):
    def test_rescore_preserves_rank_latency_and_binding(self) -> None:
        queries, qrels, frozen = fixtures()
        payload = rescore(
            queries, qrels, frozen, frozen_sha256="a" * 64, qrels_sha256="b" * 64,
            bootstrap_samples=2000, bootstrap_seed=1,
        )
        self.assertEqual(MODE, payload["mode"])
        self.assertEqual(frozen["evaluation_binding"], payload["retrieval_binding"])
        self.assertEqual(123.45, payload["results"][0]["elapsed_ms"])
        self.assertEqual(frozen["results"][0]["ranked_chunk_ids"], payload["results"][0]["ranked_chunk_ids"])
        self.assertEqual("a" * 64, payload["frozen_ranking_sha256"])
        self.assertEqual("b" * 64, payload["replacement_qrels_sha256"])

    def test_identity_and_ranking_count_fail_closed(self) -> None:
        queries, qrels, frozen = fixtures()
        bad = deepcopy(frozen)
        bad["results"].pop()
        with self.assertRaisesRegex(ValueError, "query_ranking_identity_mismatch"):
            validate_inputs(queries, qrels, bad)
        bad = deepcopy(frozen)
        bad["results"][0]["returned"] = 4
        with self.assertRaisesRegex(ValueError, "ranking_count_invalid"):
            validate_inputs(queries, qrels, bad)

    def test_incomplete_qrels_fail_closed(self) -> None:
        queries, qrels, frozen = fixtures()
        bad = deepcopy(qrels)
        bad["q2"].pop("c5")
        with self.assertRaisesRegex(ValueError, "incomplete_qrels"):
            validate_inputs(queries, bad, frozen)
        bad = deepcopy(qrels)
        bad["q1"]["c1"]["adjudicated"] = False
        with self.assertRaisesRegex(ValueError, "incomplete_qrels"):
            validate_inputs(queries, bad, frozen)


if __name__ == "__main__":
    unittest.main()
