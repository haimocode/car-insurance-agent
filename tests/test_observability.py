from __future__ import annotations

import json
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def run_isolated(source: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", textwrap.dedent(source)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        check=False,
    )


class ObservabilitySetupTests(unittest.TestCase):
    def test_setup_supports_current_opentelemetry_public_metrics_api(self) -> None:
        result = run_isolated(
            """
            import json
            from opentelemetry.sdk.metrics.view import ExplicitBucketHistogramAggregation
            import services.agent.agent_core.observability as observability

            observability.setup_observability("observability-unit-test")
            print(json.dumps({
                "initialized": observability._initialized,
                "aggregation": ExplicitBucketHistogramAggregation.__name__,
            }))
            """
        )

        self.assertEqual(0, result.returncode, result.stderr)
        payload = json.loads(result.stdout.strip())
        self.assertTrue(payload["initialized"])
        self.assertEqual("ExplicitBucketHistogramAggregation", payload["aggregation"])

    def test_setup_is_idempotent(self) -> None:
        result = run_isolated(
            """
            import json
            from unittest.mock import patch
            import services.agent.agent_core.observability as observability

            calls = {"trace": 0, "metrics": 0}
            original_trace = observability.trace.set_tracer_provider
            original_metrics = observability.metrics.set_meter_provider

            def set_trace(provider):
                calls["trace"] += 1
                return original_trace(provider)

            def set_metrics(provider):
                calls["metrics"] += 1
                return original_metrics(provider)

            with patch.object(observability.trace, "set_tracer_provider", side_effect=set_trace), \
                 patch.object(observability.metrics, "set_meter_provider", side_effect=set_metrics):
                observability.setup_observability("observability-unit-test")
                observability.setup_observability("observability-unit-test")
            print(json.dumps({"initialized": observability._initialized, "calls": calls}))
            """
        )

        self.assertEqual(0, result.returncode, result.stderr)
        payload = json.loads(result.stdout.strip())
        self.assertTrue(payload["initialized"])
        self.assertEqual({"trace": 1, "metrics": 1}, payload["calls"])

    def test_setup_failure_is_fail_open_visible_and_redacted(self) -> None:
        result = run_isolated(
            """
            import json
            import logging
            from io import StringIO
            from unittest.mock import patch
            import services.agent.agent_core.observability as observability

            output = StringIO()
            handler = logging.StreamHandler(output)
            observability.logger.addHandler(handler)
            observability.logger.setLevel(logging.WARNING)
            with patch(
                "opentelemetry.exporter.otlp.proto.grpc.metric_exporter.OTLPMetricExporter",
                side_effect=RuntimeError("secret endpoint and customer data"),
            ):
                observability.setup_observability("observability-unit-test")
            handler.flush()
            print(json.dumps({"initialized": observability._initialized, "log": output.getvalue()}))
            """
        )

        self.assertEqual(0, result.returncode, result.stderr)
        payload = json.loads(result.stdout.strip())
        self.assertFalse(payload["initialized"])
        self.assertIn("OpenTelemetry initialization failed", payload["log"])
        self.assertIn("RuntimeError", payload["log"])
        self.assertNotIn("secret endpoint", payload["log"])
        self.assertNotIn("customer data", payload["log"])

    def test_missing_api_dependency_remains_a_safe_noop(self) -> None:
        result = run_isolated(
            """
            import json
            import services.agent.agent_core.observability as observability

            observability.trace = None
            observability.setup_observability("observability-unit-test")
            print(json.dumps({"initialized": observability._initialized}))
            """
        )

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertFalse(json.loads(result.stdout.strip())["initialized"])


if __name__ == "__main__":
    unittest.main()
