from __future__ import annotations

import argparse
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from services.rag.benchmark import benchmark_profile, failure_code, parse_concurrency
from services.rag.ingest import main as ingest_main


class RagReleaseGateTests(unittest.TestCase):
    def test_parse_concurrency_is_positive_unique_and_sorted(self) -> None:
        self.assertEqual([1, 4, 8], parse_concurrency("8,1,4,4"))
        with self.assertRaises(argparse.ArgumentTypeError):
            parse_concurrency("1,0")

    def test_profile_reports_capacity_latency_and_failures(self) -> None:
        calls = 0

        def runner(_query: str) -> None:
            nonlocal calls
            calls += 1
            if calls == 2:
                raise TimeoutError("reranker timeout")

        result = benchmark_profile(
            runner, ["q"], runs=4, concurrency=1, slo_ms=10_000,
            max_error_rate=0.0, max_timeout_rate=0.0,
        )
        self.assertEqual(4, result["requests"])
        self.assertEqual(3, result["successes"])
        self.assertEqual({"timeout": 1}, result["failures"])
        self.assertEqual(0.25, result["error_rate"])
        self.assertEqual(0.25, result["timeout_rate"])
        self.assertGreater(result["throughput_qps"], 0)
        self.assertFalse(result["gate_met"])

    def test_failure_codes_preserve_deadline_and_bulkhead_reason(self) -> None:
        self.assertEqual("deadline_exceeded", failure_code(RuntimeError("dense:deadline_exceeded")))
        self.assertEqual("bulkhead_rejected", failure_code(RuntimeError("bulkhead_rejected")))

    def test_milvus_write_requires_source_and_corpus_manifests(self) -> None:
        missing_source = SimpleNamespace(
            write=True, source_manifest=None, corpus_manifest_output=None,
            knowledge_root="knowledge-base",
        )
        with patch("services.rag.ingest.parse_args", return_value=missing_source):
            with self.assertRaisesRegex(SystemExit, "requires --source-manifest"):
                ingest_main()

        missing_corpus = SimpleNamespace(
            write=True, source_manifest="sources.json", corpus_manifest_output=None,
            knowledge_root="knowledge-base",
        )
        with patch("services.rag.ingest.parse_args", return_value=missing_corpus):
            with self.assertRaisesRegex(SystemExit, "requires --corpus-manifest-output"):
                ingest_main()


if __name__ == "__main__":
    unittest.main()
