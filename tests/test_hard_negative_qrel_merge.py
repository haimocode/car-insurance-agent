from __future__ import annotations

import unittest
from copy import deepcopy

from scripts.merge_hard_negative_qrels import (
    EXPECTED_QUERY_IDS, RUBRIC_VERSION, validate_and_merge,
)


MODEL = "gpt-5.6-sol"
TASK = "/root/hard_negative_qrel_review"
RANKING_SHA = "d" * 64
CORPUS_SHA = "a" * 64
QUERY_SHA = "b" * 64


def fixtures() -> tuple[list[dict], list[dict], dict]:
    qrels, reviews, results = [], [], []
    for query_index, query_id in enumerate(EXPECTED_QUERY_IDS):
        chunk_ids = [f"chunk-{query_index:02d}-{rank:02d}" for rank in range(20)]
        results.append({"query_id": query_id, "category": "hard_negative", "ranked_chunk_ids": chunk_ids})
        for rank, chunk_id in enumerate(chunk_ids):
            qrels.append({
                "query_id": query_id, "chunk_id": chunk_id, "relevance": 0,
                "label_reason": "old", "confidence": 0.5, "untouched": f"value-{rank}",
                "corpus_version": "v500", "chunk_manifest_sha256": CORPUS_SHA,
                "query_set_sha256": QUERY_SHA,
            })
            reviews.append({
                "query_id": query_id, "chunk_id": chunk_id, "relevance": rank % 3,
                "rationale": f"独立复核第{rank + 1}项。", "confidence": 0.9,
                "corpus_version": "v500", "chunk_manifest_sha256": CORPUS_SHA,
                "query_set_sha256": QUERY_SHA,
                "provenance": {
                    "type": "independent_hard_negative_review", "model": MODEL,
                    "task_path": TASK, "ranking_result_sha256": RANKING_SHA,
                    "rubric_version": RUBRIC_VERSION,
                },
            })
    for rank in range(20):
        qrels.append({
            "query_id": "RAG500-Q2-001", "chunk_id": f"standard-{rank:02d}",
            "relevance": rank % 2, "label_reason": "must stay byte-for-byte equivalent as a row",
            "confidence": 0.7, "untouched": f"standard-{rank}", "corpus_version": "v500",
            "chunk_manifest_sha256": CORPUS_SHA, "query_set_sha256": QUERY_SHA,
        })
    return qrels, reviews, {"results": results}


class HardNegativeQrelMergeTests(unittest.TestCase):
    def test_mechanical_merge_replaces_exactly_reviewed_pairs(self) -> None:
        qrels, reviews, ranking = fixtures()
        merged, summary = validate_and_merge(
            qrels, reviews, ranking, expected_model=MODEL,
            expected_task_path=TASK, ranking_sha256=RANKING_SHA,
        )
        self.assertEqual(300, summary["reviewed_pairs"])
        self.assertEqual(len(qrels), len(merged))
        self.assertEqual("value-0", merged[0]["untouched"])
        self.assertEqual(reviews[0]["relevance"], merged[0]["relevance"])
        self.assertEqual("independent_hard_negative_review", merged[0]["review_status"])
        self.assertEqual(0, qrels[0]["relevance"], "input rows must not be mutated")
        self.assertEqual(qrels[-20:], merged[-20:], "all non-reviewed qrel rows must remain unchanged")

    def test_incomplete_or_unranked_review_is_rejected(self) -> None:
        qrels, reviews, ranking = fixtures()
        with self.assertRaisesRegex(ValueError, "review_top20_incomplete"):
            validate_and_merge(
                qrels, reviews[:-1], ranking, expected_model=MODEL,
                expected_task_path=TASK, ranking_sha256=RANKING_SHA,
            )
        bad = deepcopy(reviews)
        bad[0]["chunk_id"] = "not-ranked"
        with self.assertRaisesRegex(ValueError, "unexpected_review_pair"):
            validate_and_merge(
                qrels, bad, ranking, expected_model=MODEL,
                expected_task_path=TASK, ranking_sha256=RANKING_SHA,
            )

    def test_binding_relevance_and_provenance_are_rejected(self) -> None:
        qrels, reviews, ranking = fixtures()
        bad_relevance = deepcopy(reviews)
        bad_relevance[0]["relevance"] = 3
        with self.assertRaisesRegex(ValueError, "review_relevance_invalid"):
            validate_and_merge(
                qrels, bad_relevance, ranking, expected_model=MODEL,
                expected_task_path=TASK, ranking_sha256=RANKING_SHA,
            )
        bad_provenance = deepcopy(reviews)
        bad_provenance[0]["provenance"]["model"] = "other"
        with self.assertRaisesRegex(ValueError, "review_provenance_mismatch"):
            validate_and_merge(
                qrels, bad_provenance, ranking, expected_model=MODEL,
                expected_task_path=TASK, ranking_sha256=RANKING_SHA,
            )
        bad_binding = deepcopy(reviews)
        bad_binding[0]["query_set_sha256"] = "c" * 64
        with self.assertRaisesRegex(ValueError, "review_binding_mismatch"):
            validate_and_merge(
                qrels, bad_binding, ranking, expected_model=MODEL,
                expected_task_path=TASK, ranking_sha256=RANKING_SHA,
            )


if __name__ == "__main__":
    unittest.main()
