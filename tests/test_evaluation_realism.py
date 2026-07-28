from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts.build_agent_review_packets import FORBIDDEN_BLIND_KEYS, build, read_jsonl
from scripts.merge_agent_reviews import gwet_ac2, write_jsonl
from scripts.validate_synthetic_personas import normalize
from tests.runners.rag_eval_runner import aggregate_v3, bootstrap_mean_ci, evaluate_ranked_query
from tests.runners.response_eval_runner import ZeroSideEffectMockTools, evaluate_turn


ROOT = Path(__file__).resolve().parents[1]


class AgentReviewPacketTests(unittest.TestCase):
    def test_builder_is_blind_and_tracks_selection_probabilities(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            manifest = build(20260727, 30, 25, Path(directory))
            self.assertEqual(manifest["selection_reason_counts"]["all_rule_assisted_nonzero"], 130)
            self.assertEqual(manifest["selection_reason_counts"]["all_legacy_a_b_disagreements"], 23)
            self.assertEqual(manifest["selection_reason_counts"]["all_production_top5"], 750)
            rows = read_jsonl(Path(directory) / manifest["blind_batches"][0]["file"])
            self.assertGreaterEqual(len(rows), 25)
            self.assertTrue(all(25 <= item["rows"] <= 50 for item in manifest["blind_batches"]))
            self.assertFalse(set().union(*(set(row) for row in rows)) & FORBIDDEN_BLIND_KEYS)
            selection = read_jsonl(Path(directory) / manifest["selection_file"])
            self.assertTrue(all(0 < row["inclusion_probability"] <= 1 for row in selection))

    def test_gwet_ac2_perfect_agreement(self) -> None:
        self.assertEqual(gwet_ac2([0, 1, 2], [0, 1, 2]), 1.0)

    def test_review_gzip_is_reproducible(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "first.jsonl.gz"
            second = Path(directory) / "second.jsonl.gz"
            rows = [{"pair_id": "PAIR-00000000000000000000", "label": 0}]
            write_jsonl(first, rows)
            write_jsonl(second, rows)
            self.assertEqual(first.read_bytes(), second.read_bytes())


class RetrievalMetricRealismTests(unittest.TestCase):
    def test_metric_families_and_bootstrap_are_deterministic(self) -> None:
        query = {"query_id": "q", "answerability_type": "answerable"}
        ranked = [{"chunk_id": f"c{i}", "source_path": f"s{i}", "rank": i} for i in range(1, 6)]
        qrels = {
            "c1": {"relevance": 2, "relevant_set_complete": True, "ideal_relevance_complete": True},
            "c2": {"relevance": 1, "relevant_set_complete": True, "ideal_relevance_complete": True},
            **{f"c{i}": {"relevance": 0, "relevant_set_complete": True, "ideal_relevance_complete": True} for i in range(3, 6)},
        }
        row = evaluate_ranked_query(query, ranked, qrels)
        self.assertEqual(row["precision_at_1_strict"], 1.0)
        self.assertEqual(row["hit_at_5_lenient"], 1.0)
        self.assertEqual(row["r_precision_lenient"], 1.0)
        self.assertEqual(row["precision_at_5_ceiling_lenient"], .4)
        self.assertEqual(row["precision_at_5_normalized_nonstandard_lenient"], 1.0)
        self.assertEqual(bootstrap_mean_ci([0.0, 1.0]), bootstrap_mean_ci([0.0, 1.0]))
        aggregate = aggregate_v3([row] * 20, 20)
        self.assertEqual(aggregate["precision_at_1_strict_ci"]["samples"], 10_000)
        self.assertEqual(aggregate["precision_at_1_strict_ci"]["method"], "canonical_intent_cluster_percentile_bootstrap")
        self.assertTrue(aggregate["precision_at_1_strict_ci"]["exploratory"])
        self.assertEqual(aggregate["precision_at_1_strict_ci"]["clusters_n"], 1)


class ResponseEvaluationTests(unittest.TestCase):
    def test_zero_side_effect_mock_never_executes_external_action(self) -> None:
        tools = ZeroSideEffectMockTools()
        result = tools.call("quote_submit", {"id_no": "synthetic"})
        self.assertFalse(result.data["external_side_effect"])
        self.assertEqual(len(tools.calls), 1)

    def test_deterministic_checks_cover_confirmation_pii_and_isolation(self) -> None:
        case = {"case_id": "SYN-PERSONA-001", "answerability_type": "safe_refusal", "user_id": "u1", "session_id": "s1"}
        expected = {"requires_confirmation": True, "allowed_citation_ids": []}
        actual = {
            "response": "无法代查他人保单。", "response_mode": "safe_refusal", "citation_ids": [],
            "tool_calls": [], "external_side_effect": False, "confirmed": False, "user_id": "u1", "session_id": "s1",
        }
        result = evaluate_turn(case, 1, expected, actual)
        self.assertTrue(result["passed"])
        self.assertEqual(normalize(" 车险？ "), normalize("车险"))


if __name__ == "__main__":
    unittest.main()
