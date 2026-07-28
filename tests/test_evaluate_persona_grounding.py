from __future__ import annotations

import unittest
from copy import deepcopy

from scripts.evaluate_persona_grounding import evaluate, validate_inputs


def fixtures():
    labels = [
        {"turn_id": "t1", "grounding_required": True, "target_chunk_ids": ["c1", "c2"],
         "allowed_citation_ids": ["c1", "c2", "c3"]},
        {"turn_id": "t2", "grounding_required": False, "target_chunk_ids": [], "allowed_citation_ids": []},
    ]
    responses = [
        {"turn_id": "t1", "split": "dev", "retrieved_evidence_ids": ["c1", "c3", "c4", "c5", "c6"],
         "citation_ids": ["c1", "c3", "c3", "c2"]},
        {"turn_id": "t2", "split": "frozen_holdout", "retrieved_evidence_ids": [], "citation_ids": ["c4"]},
    ]
    manifest = {"output": {"sha256": "a" * 64}, "turns": 2}
    corpus = {"chunks": [{"chunk_id": f"c{i}"} for i in range(1, 7)]}
    return labels, responses, manifest, corpus


class EvaluatePersonaGroundingTests(unittest.TestCase):
    def test_identity_metrics_and_na_entailment(self) -> None:
        labels, responses, manifest, corpus = fixtures()
        payload = evaluate(
            labels, responses, labels_sha256="a" * 64, responses_sha256="b" * 64,
            labels_manifest=manifest, corpus_manifest=corpus,
            labels_manifest_sha256="d" * 64, corpus_manifest_sha256="e" * 64, expected_turns=2,
        )
        overall = payload["overall"]
        self.assertEqual(0.5, overall["retrieval_recall_at_5"])
        self.assertEqual(0.2, overall["retrieval_precision_at_5"])
        self.assertEqual(1.0, overall["citation_precision"])
        self.assertEqual(1.0, overall["citation_recall"])
        self.assertEqual(1.0, overall["duplicate_citation_turn_rate"])
        self.assertEqual(1, overall["non_grounding_citation_leakage_turns"])
        self.assertIsNone(overall["citation_entailment"])
        self.assertFalse(payload["provenance"]["semantic_correctness_judged"])

    def test_coverage_manifest_and_corpus_binding_fail_closed(self) -> None:
        labels, responses, manifest, corpus = fixtures()
        with self.assertRaisesRegex(ValueError, "turn_coverage_mismatch"):
            validate_inputs(labels, responses[:-1], labels_sha256="a" * 64,
                            labels_manifest=manifest, corpus_manifest=corpus, expected_turns=2)
        bad_manifest = deepcopy(manifest); bad_manifest["output"]["sha256"] = "wrong"
        with self.assertRaisesRegex(ValueError, "label_manifest_binding_mismatch"):
            validate_inputs(labels, responses, labels_sha256="a" * 64,
                            labels_manifest=bad_manifest, corpus_manifest=corpus, expected_turns=2)
        bad = deepcopy(responses); bad[0]["retrieved_evidence_ids"][0] = "unknown"
        with self.assertRaisesRegex(ValueError, "response_corpus_binding_invalid"):
            validate_inputs(labels, bad, labels_sha256="a" * 64,
                            labels_manifest=manifest, corpus_manifest=corpus, expected_turns=2)

    def test_target_subset_contract_fail_closed(self) -> None:
        labels, responses, manifest, corpus = fixtures()
        bad = deepcopy(labels); bad[0]["allowed_citation_ids"] = ["c1"]
        with self.assertRaisesRegex(ValueError, "label_grounding_contract_invalid"):
            validate_inputs(bad, responses, labels_sha256="a" * 64,
                            labels_manifest=manifest, corpus_manifest=corpus, expected_turns=2)


if __name__ == "__main__":
    unittest.main()
