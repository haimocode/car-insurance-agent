from __future__ import annotations

import unittest
from copy import deepcopy

from scripts.merge_persona_target_labels import merge_labels


def semantic(target: str = "") -> dict:
    targets = [target] if target else []
    return {
        "grounding_required": bool(targets), "expected_concepts": ["concept"],
        "required_facts": ["fact"] if targets else [], "forbidden_content": ["forbidden"],
        "target_chunk_ids": targets, "allowed_citation_ids": targets,
    }


def fixtures():
    adapter = [{"turn_id": turn_id, "frozen": True} for turn_id in ("t1", "t2", "t3")]
    a = [
        {"turn_id": "t1", **semantic("c1")},
        {"turn_id": "t2", **semantic("c1")},
        {"turn_id": "t3", **semantic()},
    ]
    b = [
        {"turn_id": "t1", **semantic("c1"), "expected_concepts": ["different proposal"]},
        {"turn_id": "t2", **semantic("c2")},
        {"turn_id": "t3", **semantic("c3")},
    ]
    completed = [
        {"turn_id": "t2", **semantic("c2"), "provenance": {"type": "third_party_adjudication"}},
        {"turn_id": "t3", **semantic(), "provenance": {"type": "third_party_adjudication"}},
    ]
    supplemental = [
        {"turn_id": "t1", **semantic("c1"), "provenance": {"type": "third_party_supplemental_adjudication"}},
    ]
    return a, b, completed, supplemental, adapter


class MergePersonaTargetLabelsTests(unittest.TestCase):
    def test_exact_agreement_or_validated_adjudication_only(self) -> None:
        a, b, completed, supplemental, adapter = fixtures()
        output, summary = merge_labels(
            a, b, completed, supplemental, adapter, expected_total=3, expected_disagreements=2,
        )
        self.assertEqual({"turns": 3, "agreed_evidence_semantic_disputes": 1, "adjudicated_disagreements": 2}, summary)
        self.assertEqual(["c1"], output[0]["target_chunk_ids"])
        self.assertEqual("validated_supplemental_third_party_adjudication", output[0]["semantic_label_provenance"]["resolution"])
        self.assertEqual(["c2"], output[1]["target_chunk_ids"])
        self.assertEqual([], output[2]["target_chunk_ids"])
        self.assertEqual("validated_third_party_adjudication", output[2]["semantic_label_provenance"]["resolution"])

    def test_partition_and_coverage_fail_closed(self) -> None:
        a, b, completed, supplemental, adapter = fixtures()
        with self.assertRaisesRegex(ValueError, "label_adapter_coverage_mismatch"):
            merge_labels(a[:-1], b, completed, supplemental, adapter, expected_total=3, expected_disagreements=2)
        with self.assertRaisesRegex(ValueError, "adjudication_partition_mismatch"):
            merge_labels(a, b, completed[:-1], supplemental, adapter, expected_total=3, expected_disagreements=2)
        with self.assertRaisesRegex(ValueError, "supplemental_partition_mismatch"):
            merge_labels(a, b, completed, [], adapter, expected_total=3, expected_disagreements=2)
        with self.assertRaisesRegex(ValueError, "agreement_partition_mismatch"):
            merge_labels(a, b, completed, supplemental, adapter, expected_total=3, expected_disagreements=1)

    def test_never_unions_and_rejects_invalid_subset(self) -> None:
        a, b, completed, supplemental, adapter = fixtures()
        bad = deepcopy(completed)
        bad[0]["target_chunk_ids"] = ["c2"]
        bad[0]["allowed_citation_ids"] = ["c1"]
        with self.assertRaisesRegex(ValueError, "target_not_subset_of_allowed"):
            merge_labels(a, b, bad, supplemental, adapter, expected_total=3, expected_disagreements=2)


if __name__ == "__main__":
    unittest.main()
