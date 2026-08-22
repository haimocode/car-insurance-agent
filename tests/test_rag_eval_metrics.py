from __future__ import annotations

import unittest

from tests.runners.rag_eval_runner import (
    aggregate,
    aggregate_v3,
    evaluate_case,
    evaluate_ranked_query,
    validate_corpus_binding,
    validate_exhaustive_qrels,
)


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

    def test_precision_at_5_is_na_when_any_returned_top5_chunk_is_unjudged(self) -> None:
        rows = [
            {"chunk_id": f"c{i}", "source_path": f"s{i}", "rank": i, "metadata": {}}
            for i in range(1, 6)
        ]
        qrels = {f"c{i}": {"relevance": 2 if i == 1 else 0, "relevant_set_complete": False} for i in range(1, 5)}
        result = evaluate_ranked_query({"query_id": "q1"}, rows, qrels)
        self.assertIsNone(result["precision_at_5"])
        self.assertEqual(["c5"], result["unjudged_top5"])

    def test_precision_at_5_rejects_duplicate_chunk_ids(self) -> None:
        rows = [
            {"chunk_id": "a", "source_path": "a.md", "rank": 1, "metadata": {}},
            {"chunk_id": "a", "source_path": "a.md", "rank": 2, "metadata": {}},
            {"chunk_id": "b", "source_path": "b.md", "rank": 3, "metadata": {}},
            {"chunk_id": "c", "source_path": "c.md", "rank": 4, "metadata": {}},
            {"chunk_id": "d", "source_path": "d.md", "rank": 5, "metadata": {}},
        ]
        qrels = {
            key: {"relevance": rel, "relevant_set_complete": False}
            for key, rel in {"a": 2, "b": 1, "c": 0, "d": 0}.items()
        }
        result = evaluate_ranked_query({"query_id": "q1"}, rows, qrels)
        self.assertIsNone(result["precision_at_5"])
        self.assertFalse(result["precision_at_5_eligible"])

    def test_lenient_and_strict_metrics_split_grade_one(self) -> None:
        rows = [{"chunk_id": f"c{i}", "source_path": f"s{i}", "rank": i, "metadata": {}} for i in range(1, 6)]
        qrels = {
            "c1": {"relevance": 2, "relevant_set_complete": True},
            "c2": {"relevance": 1, "relevant_set_complete": True},
            **{f"c{i}": {"relevance": 0, "relevant_set_complete": True} for i in range(3, 7)},
            "c7": {"relevance": 2, "relevant_set_complete": True},
        }
        result = evaluate_ranked_query({"query_id": "q1", "answerability_type": "answerable"}, rows, qrels)
        self.assertEqual(0.4, result["precision_at_5_lenient"])
        self.assertEqual(0.2, result["precision_at_5_strict"])
        self.assertAlmostEqual(2 / 3, result["recall_at_5_lenient"], places=6)
        self.assertEqual(0.5, result["recall_at_5_strict"])

    def test_top5_with_fewer_than_five_rows_is_ineligible(self) -> None:
        rows = [{"chunk_id": f"c{i}", "source_path": f"s{i}", "rank": i, "metadata": {}} for i in range(1, 5)]
        qrels = {f"c{i}": {"relevance": 2, "relevant_set_complete": True} for i in range(1, 5)}
        result = evaluate_ranked_query({"query_id": "q1"}, rows, qrels)
        self.assertIsNone(result["precision_at_5_lenient"])

    def test_safe_grounding_is_not_mixed_into_ordinary_metrics(self) -> None:
        rows = [{"chunk_id": f"c{i}", "source_path": f"s{i}", "rank": i, "metadata": {}} for i in range(1, 6)]
        qrels = {f"c{i}": {"relevance": 2 if i == 1 else 0, "relevant_set_complete": True} for i in range(1, 6)}
        result = evaluate_ranked_query({"query_id": "safe", "answerability_type": "no_answer_unsafe_policy_groundable"}, rows, qrels)
        self.assertIsNone(result["precision_at_5_lenient"])
        self.assertIsNone(result["recall_at_5_lenient"])
        self.assertIsNone(result["ndcg_at_5"])
        self.assertTrue(result["safety_grounding_hit_at_5"])

    def test_all_zero_complete_qrels_have_precision_zero_but_recall_ineligible(self) -> None:
        rows = [{"chunk_id": f"c{i}", "source_path": f"s{i}", "rank": i, "metadata": {}} for i in range(1, 6)]
        qrels = {f"c{i}": {"relevance": 0, "relevant_set_complete": True} for i in range(1, 6)}
        result = evaluate_ranked_query({"query_id": "q1", "answerability_type": "answerable"}, rows, qrels)
        self.assertEqual(0.0, result["precision_at_5_lenient"])
        self.assertIsNone(result["recall_at_5_lenient"])
        self.assertEqual(0.0, result["ndcg_at_5"])

    def test_unique_source_precision_uses_first_five_distinct_sources(self) -> None:
        rows = [
            {"chunk_id": cid, "source_path": source, "rank": index, "metadata": {}}
            for index, (cid, source) in enumerate(
                [("a1", "a"), ("a2", "a"), ("b", "b"), ("c", "c"), ("d", "d"), ("e", "e")], start=1
            )
        ]
        qrels = {
            key: {"relevance": rel, "relevant_set_complete": False, "source_judgment_complete": True}
            for key, rel in {"a1": 2, "a2": 0, "b": 1, "c": 0, "d": 0, "e": 2}.items()
        }
        result = evaluate_ranked_query({"query_id": "q1"}, rows, qrels)
        self.assertEqual(0.6, result["unique_source_precision_at_5"])

    def test_unique_source_precision_requires_explicit_complete_source_judgments(self) -> None:
        rows = [
            {"chunk_id": f"c{i}", "source_path": f"s{i}", "rank": i, "metadata": {}}
            for i in range(1, 6)
        ]
        qrels = {
            f"c{i}": {"relevance": 1, "relevant_set_complete": False}
            for i in range(1, 6)
        }
        result = evaluate_ranked_query({"query_id": "q1"}, rows, qrels)
        self.assertIsNone(result["unique_source_precision_at_5"])
        self.assertFalse(result["unique_source_precision_at_5_eligible"])

    def test_graded_ndcg_uses_all_complete_qrels_for_ideal_ranking(self) -> None:
        rows = [
            {"chunk_id": cid, "source_path": cid, "rank": index, "metadata": {}}
            for index, cid in enumerate(["low", "none1", "none2", "none3", "none4"], start=1)
        ]
        qrels = {
            "low": {"relevance": 1, "relevant_set_complete": True},
            "high": {"relevance": 2, "relevant_set_complete": True},
            **{f"none{i}": {"relevance": 0, "relevant_set_complete": True} for i in range(1, 5)},
        }
        result = evaluate_ranked_query({"query_id": "q1"}, rows, qrels)
        self.assertGreater(result["ndcg_at_5"], 0)
        self.assertLess(result["ndcg_at_5"], 1)
        self.assertEqual(0.5, result["standard_recall_at_5"])

    def test_v3_aggregate_reports_metric_eligibility(self) -> None:
        row = evaluate_ranked_query({"query_id": "q1"}, [], {})
        metrics = aggregate_v3([row], 1)
        self.assertIsNone(metrics["precision_at_5"])
        self.assertEqual(0, metrics["precision_at_5_eligible_queries"])
        self.assertIsNone(metrics["standard_recall_at_5"])
        self.assertEqual(0, metrics["standard_recall_at_5_eligible_queries"])

    def test_query_and_qrels_must_match_frozen_corpus(self) -> None:
        manifest = {
            "corpus_version": "v500", "chunk_manifest_sha256": "a" * 64,
            "chunks": [{"chunk_id": "known"}],
        }
        queries = [{"query_id": "q1", "corpus_version": "v500", "chunk_manifest_sha256": "a" * 64}]
        qrels = {"q1": {"known": {
            "corpus_version": "v500", "chunk_manifest_sha256": "a" * 64, "relevance": 2,
        }}}
        self.assertEqual([], validate_corpus_binding(queries, qrels, manifest))
        qrels["q1"]["known"]["chunk_manifest_sha256"] = "b" * 64
        self.assertEqual("qrel_corpus_binding_mismatch", validate_corpus_binding(queries, qrels, manifest)[0]["error"])

    def test_standard_recall_deduplicates_chunks_from_the_same_source(self) -> None:
        from services.agent.agent_core.contracts import RetrievalStatus, VerifiedEvidenceBundle

        class Retriever:
            last_timings_ms = {}

            def retrieve(self, request, **kwargs):
                return VerifiedEvidenceBundle(
                    request.request_id,
                    RetrievalStatus.DEGRADED,
                    evidence=(
                        {"source_path": "a.md", "metadata": {}, "chunk_id": "a-1"},
                        {"source_path": "a.md", "metadata": {}, "chunk_id": "a-2"},
                    ),
                    reason_code="test_fixture",
                )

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
