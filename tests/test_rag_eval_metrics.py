from __future__ import annotations

import unittest

from tests.runners.rag_eval_runner import aggregate, evaluate_case


class RagEvaluationMetricTests(unittest.TestCase):
    def test_source_hit_is_not_labelled_as_standard_recall(self) -> None:
        result = aggregate([{
            "elapsed_ms": 1, "source_hit_at_5": True, "source_hit_at_20": True,
            "reciprocal_rank_at_5": 1, "ndcg_at_5": 1, "filter_ok": True,
            "carrier_leakage": [], "relevant_set_complete": False,
            "standard_recall_at_5": None, "standard_recall_at_20": None,
        }], 1)
        self.assertEqual(1.0, result["source_hit_rate_at_5"])
        self.assertNotIn("recall_at_5", result)
        self.assertNotIn("standard_recall_at_5", result)

    def test_standard_recall_requires_complete_relevant_set(self) -> None:
        result = aggregate([{
            "elapsed_ms": 1, "source_hit_at_5": True, "source_hit_at_20": True,
            "reciprocal_rank_at_5": 1, "ndcg_at_5": 1, "filter_ok": True,
            "carrier_leakage": [], "relevant_set_complete": True,
            "standard_recall_at_5": 0.5, "standard_recall_at_20": 1.0,
        }], 1)
        self.assertEqual(0.5, result["standard_recall_at_5"])
        self.assertEqual(1.0, result["standard_recall_at_20"])

    def test_standard_recall_deduplicates_chunks_from_the_same_source(self) -> None:
        class Retriever:
            last_timings_ms = {}

            def retrieve(self, *args, **kwargs):
                return [
                    {"source_path": "a.md", "metadata": {}},
                    {"source_path": "a.md", "metadata": {}},
                ]

        result = evaluate_case(Retriever(), {
            "case_id": "duplicate-source",
            "query": "q",
            "expected_source_paths": ["a.md"],
            "relevant_set_complete": True,
            "relevant_source_paths": ["a.md", "b.md"],
        })
        self.assertEqual(0.5, result["standard_recall_at_5"])


if __name__ == "__main__":
    unittest.main()
