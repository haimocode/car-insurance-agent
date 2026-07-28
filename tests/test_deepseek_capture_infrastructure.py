from __future__ import annotations

import importlib
import io
import json
import os
import socket
import ssl
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from services.agent.agent_core.llm import DeepSeekClient, LLMConfig
from tests.runners import agent_response_capture_runner as capture_runner


VALID_KEY = "sk-abcdefghijklmnopqrstuvwxyz123456"


def config(**updates):
    values = {
        "provider": "deepseek", "api_key": VALID_KEY,
        "base_url": "https://api.deepseek.com", "model": "deepseek-chat",
        "timeout_seconds": 5.0,
    }
    values.update(updates)
    return LLMConfig(**values)


class DummyResponse:
    def __init__(self, payload: bytes, headers: dict[str, str] | None = None):
        self.payload = payload
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.payload


class LLMConfigurationTests(unittest.TestCase):
    def test_configuration_fails_closed_without_leaking_secret(self) -> None:
        self.assertEqual(config(api_key="").validation_error(), "missing_api_key")
        self.assertEqual(config(api_key="sk-your-key-here").validation_error(), "invalid_api_key")
        self.assertEqual(config(provider="other").validation_error(), "invalid_provider")
        self.assertEqual(config(timeout_seconds=float("nan")).validation_error(), "invalid_timeout")
        self.assertEqual(config(base_url="http://api.deepseek.com").validation_error(), "invalid_endpoint")
        self.assertEqual(config(base_url="https://u:p@api.deepseek.com?q=secret").validation_error(), "invalid_endpoint")
        self.assertEqual(config(base_url="https://example.com").validation_error(), "endpoint_host_not_allowed")
        self.assertEqual(
            config(base_url="https://llm.internal.example").validation_error(
                allowed_hosts={"llm.internal.example"},
            ),
            "",
        )

    def test_dotenv_is_entrypoint_only_and_explicit_empty_environment_wins(self) -> None:
        with mock.patch("dotenv.load_dotenv") as loader:
            importlib.reload(capture_runner)
            loader.assert_not_called()
        with tempfile.TemporaryDirectory() as directory:
            dotenv_path = Path(directory) / ".env"
            dotenv_path.write_text(f"DEEPSEEK_API_KEY={VALID_KEY}\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": ""}, clear=False):
                capture_runner.load_project_environment(dotenv_path)
                self.assertEqual(os.environ["DEEPSEEK_API_KEY"], "")
            with mock.patch.dict(os.environ, {}, clear=False):
                previous = os.environ.pop("DEEPSEEK_API_KEY", None)
                try:
                    capture_runner.load_project_environment(dotenv_path)
                    self.assertEqual(os.environ["DEEPSEEK_API_KEY"], VALID_KEY)
                finally:
                    os.environ.pop("DEEPSEEK_API_KEY", None)
                    if previous is not None:
                        os.environ["DEEPSEEK_API_KEY"] = previous


class DeepSeekEvidenceTests(unittest.TestCase):
    @staticmethod
    def _json_response(content: str, *, usage: dict | None = None) -> DummyResponse:
        payload = {
            "id": "request-safe-1", "model": "deepseek-chat",
            "choices": [{"message": {"content": content}}],
            "usage": usage or {},
        }
        return DummyResponse(json.dumps(payload).encode(), {"x-request-id": "header-safe-1"})

    def test_parsed_json_is_not_business_schema_valid(self) -> None:
        client = DeepSeekClient(config())
        response = self._json_response(
            '{"ok":true}', usage={"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
        )
        with mock.patch("urllib.request.urlopen", return_value=response):
            self.assertEqual(client.complete_json("system secret", "user secret"), {"ok": True})
        evidence = client.last_invocation
        self.assertTrue(evidence["success"])
        self.assertTrue(evidence["parsed"])
        self.assertFalse(evidence["schema_valid"])
        self.assertEqual(evidence["total_tokens"], 5)
        self.assertEqual(evidence["attempt_count"], 1)
        serialized = json.dumps(evidence)
        self.assertNotIn(VALID_KEY, serialized)
        self.assertNotIn("system secret", serialized)
        self.assertNotIn("user secret", serialized)

    def test_response_and_assistant_json_errors_are_distinct(self) -> None:
        client = DeepSeekClient(config())
        with mock.patch("urllib.request.urlopen", return_value=DummyResponse(b"not-json")):
            self.assertIsNone(client.complete_json("s", "u"))
        self.assertEqual(client.last_invocation["fallback_reason"], "invalid_response_json")
        with mock.patch(
            "urllib.request.urlopen", return_value=self._json_response("not-json"),
        ):
            self.assertIsNone(client.complete_json("s", "u"))
        self.assertEqual(client.last_invocation["fallback_reason"], "invalid_assistant_json")

    def test_http_errors_are_sanitized_and_categorized(self) -> None:
        for status, expected in ((401, "http_401"), (402, "http_402"), (403, "http_403"),
                                 (429, "http_429"), (503, "http_5xx"), (418, "http_error")):
            client = DeepSeekClient(config())
            error = urllib.error.HTTPError(
                "https://api.deepseek.com/chat/completions", status, "body-secret", {},
                io.BytesIO(b'{"secret":"response-body"}'),
            )
            with mock.patch("urllib.request.urlopen", side_effect=error):
                self.assertIsNone(client.complete_json("prompt-secret", "user-secret"))
            evidence = client.last_invocation
            self.assertEqual(evidence["fallback_reason"], expected)
            self.assertEqual(evidence["http_status"], status)
            serialized = json.dumps(evidence)
            self.assertNotIn("body-secret", serialized)
            self.assertNotIn("response-body", serialized)
            self.assertNotIn(VALID_KEY, serialized)

    def test_network_errors_are_categorized(self) -> None:
        permission = OSError()
        permission.winerror = 10013
        cases = (
            (urllib.error.URLError(permission), "network_permission_denied"),
            (urllib.error.URLError(socket.gaierror()), "dns_error"),
            (urllib.error.URLError(ssl.SSLError()), "tls_error"),
            (urllib.error.URLError(socket.timeout()), "timeout"),
            (urllib.error.URLError(OSError()), "network_error"),
        )
        for error, expected in cases:
            client = DeepSeekClient(config())
            with mock.patch("urllib.request.urlopen", side_effect=error):
                self.assertIsNone(client.complete_json("s", "u"))
            self.assertEqual(client.last_invocation["fallback_reason"], expected)
            self.assertEqual(client.last_invocation["retry_count"], 0)

    def test_next_http_or_success_invocation_clears_schema_failure_residue(self) -> None:
        client = DeepSeekClient(config())
        client.last_invocation["schema_failure_code"] = "intent_keys"
        error = urllib.error.HTTPError(
            "https://api.deepseek.com/chat/completions", 503, "failure", {}, io.BytesIO(b"ignored"),
        )
        with mock.patch("urllib.request.urlopen", side_effect=error):
            self.assertIsNone(client.complete_json("s", "u"))
        self.assertEqual(client.last_invocation["schema_failure_code"], "")

        client.last_invocation["schema_failure_code"] = "intent_keys"
        with mock.patch("urllib.request.urlopen", return_value=self._json_response('{"ok":true}')):
            self.assertEqual(client.complete_json("s", "u"), {"ok": True})
        self.assertEqual(client.last_invocation["schema_failure_code"], "")

        client.last_invocation["schema_failure_code"] = "intent_entity_key"
        with mock.patch("urllib.request.urlopen", return_value=self._json_response("not-json")):
            self.assertIsNone(client.complete_json("s", "u"))
        self.assertEqual(client.last_invocation["fallback_reason"], "invalid_assistant_json")
        self.assertEqual(client.last_invocation["schema_failure_code"], "")


class CaptureGateTests(unittest.TestCase):
    def test_capture_schema_failure_code_has_independent_allowlist(self) -> None:
        valid = capture_runner.sanitize_llm_evidence({
            "fallback_reason": "advice_schema_invalid", "schema_failure_code": "keys",
        })
        self.assertEqual(valid["schema_failure_code"], "keys")
        intent_valid = capture_runner.sanitize_llm_evidence({
            "fallback_reason": "intent_schema_invalid", "schema_failure_code": "intent_entity_key",
        })
        self.assertEqual(intent_valid["schema_failure_code"], "intent_entity_key")
        for misplaced in (
            {"fallback_reason": "intent_schema_invalid", "schema_failure_code": "keys"},
            {"fallback_reason": "advice_schema_invalid", "schema_failure_code": "intent_keys"},
            {"fallback_reason": "http_500", "schema_failure_code": "intent_keys"},
        ):
            with self.subTest(misplaced=misplaced):
                self.assertNotIn("schema_failure_code", capture_runner.sanitize_llm_evidence(misplaced))
        poisoned = capture_runner.sanitize_llm_evidence({
            "fallback_reason": "advice_schema_invalid", "schema_failure_code": "raw=secret",
        })
        self.assertNotIn("schema_failure_code", poisoned)
        self.assertNotIn("secret", json.dumps(poisoned))

    def test_layer_classification_is_whole_turn_not_any_success(self) -> None:
        event = {"event": "llm_invocation", "attempted": True, "success": True, "schema_valid": True}
        failed = {"event": "llm_invocation", "attempted": True, "success": False, "schema_valid": False}
        schema_failed = {
            "event": "llm_invocation", "attempted": True, "success": True, "schema_valid": False,
            "fallback_reason": "intent_schema_invalid", "schema_failure_code": "intent_keys",
        }
        self.assertEqual(capture_runner.classify_llm_layer([]), "deterministic_only")
        self.assertEqual(capture_runner.classify_llm_layer([event]), "configured_real")
        self.assertEqual(capture_runner.classify_llm_layer([event, failed]), "partial_real_fallback")
        self.assertEqual(capture_runner.classify_llm_layer([failed]), "deterministic_fallback")
        self.assertEqual(capture_runner.classify_llm_layer([schema_failed]), "deterministic_fallback")

    def test_preflight_aborts_on_business_schema_failure(self) -> None:
        class FakeClient:
            last_invocation = {
                "attempted": True, "success": True, "schema_valid": False,
                "fallback_reason": "", "provider": "deepseek", "model": "deepseek-chat",
            }

            def complete_json(self, *args):
                return {"unexpected": True}

        with self.assertRaisesRegex(RuntimeError, "preflight_schema_invalid"):
            capture_runner.require_llm_preflight(FakeClient())

    def test_resume_binding_and_overwrite_are_fail_closed(self) -> None:
        expected = {"collection": "immutable", "require_real_llm": True}
        with self.assertRaisesRegex(ValueError, "resume_manifest_binding_mismatch"):
            capture_runner.validate_resume_binding(
                {"run_binding": {"collection": "changed"}}, expected,
                require_real_llm=True, legacy={},
            )
        with self.assertRaisesRegex(ValueError, "resume_manifest_binding_mismatch"):
            capture_runner.validate_resume_binding(
                {"collection": "immutable"}, expected,
                require_real_llm=True, legacy={"collection": "immutable"},
            )
        with tempfile.TemporaryDirectory() as directory:
            output, manifest = Path(directory) / "out.jsonl", Path(directory) / "manifest.json"
            output.write_text("existing", encoding="utf-8")
            with self.assertRaisesRegex(FileExistsError, "capture_output_exists"):
                capture_runner.ensure_new_output_policy(output, manifest, resume=False)
            with self.assertRaisesRegex(FileNotFoundError, "resume_manifest_required"):
                capture_runner.ensure_new_output_policy(output, manifest, resume=True)

    def test_contract_v2_rejects_v1_resume_binding(self) -> None:
        self.assertEqual("deepseek-business-json-v2", capture_runner.LLM_CONTRACT_VERSION)
        expected = {"collection": "immutable", "llm_contract_version": capture_runner.LLM_CONTRACT_VERSION}
        prior = {"run_binding": {**expected, "llm_contract_version": "deepseek-business-json-v1"}}
        with self.assertRaisesRegex(ValueError, "resume_manifest_binding_mismatch"):
            capture_runner.validate_resume_binding(
                prior, expected, require_real_llm=True, legacy={},
            )

    def test_require_real_resume_replays_partial_and_fallback_case(self) -> None:
        turns = [
            {"case_id": "a", "turn_index": 1}, {"case_id": "a", "turn_index": 2},
            {"case_id": "b", "turn_index": 1},
        ]
        frozen = [
            {"case_id": "a", "turn_index": 1, "llm_layer": "configured_real"},
            {"case_id": "a", "turn_index": 2, "llm_layer": "partial_real_fallback"},
            {"case_id": "b", "turn_index": 1, "llm_layer": "deterministic_only"},
        ]
        self.assertEqual(
            capture_runner.completed_resume_cases(turns, frozen, require_real_llm=True), {"b"},
        )
        self.assertEqual(
            capture_runner.completed_resume_cases(turns, frozen, require_real_llm=False), {"a", "b"},
        )

    def test_manifest_aggregate_counts_layers_attempts_retries_and_tokens(self) -> None:
        rows = [{
            "llm_layer": "configured_real",
            "llm_invocations": [{
                "attempted": True, "success": True, "attempt_count": 1, "retry_count": 0,
                "prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6,
            }],
        }, {
            "llm_layer": "partial_real_fallback",
            "llm_invocations": [{
                "attempted": True, "success": False, "attempt_count": 1, "retry_count": 0,
                "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0,
            }],
        }]
        result = capture_runner.aggregate_llm(rows)
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(result["successes"], 1)
        self.assertEqual(result["failures"], 1)
        self.assertEqual(result["total_tokens"], 6)
        self.assertEqual(result["turn_layers"]["partial_real_fallback"], 1)


if __name__ == "__main__":
    unittest.main()
