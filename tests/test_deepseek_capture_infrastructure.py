from __future__ import annotations

import importlib
import io
import json
import os
import socket
import ssl
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from services.agent.agent_core.llm import DeepSeekClient, LLMConfig
from services.agent.agent_core.react_agent import AutoInsuranceReActAgent
from tests.runners import agent_response_capture_runner as capture_runner


VALID_KEY = "sk-abcdefghijklmnopqrstuvwxyz123456"


def config(**updates):
    values = {
        "provider": "deepseek", "api_key": VALID_KEY,
        "base_url": "https://api.deepseek.com", "model": "deepseek-chat",
        "timeout_seconds": 15.0,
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


class MainFakeClient:
    def __init__(self) -> None:
        self.config = config()
        self.invocation_history: list[dict] = []
        self.last_invocation = {"attempted": False, "attempt_count": 0}

    def validate_config(self, *, strict: bool = False) -> str:
        return ""


class MainFakeRetriever:
    def __init__(self, *, collection: str) -> None:
        self.collection = collection


class LLMConfigurationTests(unittest.TestCase):
    def test_intent_timeout_defaults_to_15_seconds_and_allows_explicit_override(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(15.0, LLMConfig.from_env().timeout_seconds)
        with mock.patch.dict(os.environ, {"LLM_TIMEOUT_SECONDS": "21.5"}, clear=False):
            self.assertEqual(21.5, LLMConfig.from_env().timeout_seconds)

    def test_capture_timeout_binding_uses_each_effective_client_config(self) -> None:
        with mock.patch.dict(os.environ, {
            "LLM_TIMEOUT_SECONDS": "15",
            "ADVICE_LLM_TIMEOUT_SECONDS": "19.1254",
        }, clear=False):
            intent_client = DeepSeekClient()
            advice_client = AutoInsuranceReActAgent._default_advice_llm()
        self.assertEqual(15.0, capture_runner.effective_timeout_seconds(intent_client))
        self.assertEqual(19.125, capture_runner.effective_timeout_seconds(advice_client))
        self.assertEqual(0.0, capture_runner.effective_timeout_seconds(object()))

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
    @staticmethod
    def _budget_main_argv(
        turns: Path, output: Path, manifest: Path, *, max_attempts: int, resume: bool = False,
    ) -> list[str]:
        argv = [
            "agent_response_capture_runner.py", "--turns", str(turns),
            "--output", str(output), "--manifest", str(manifest),
            "--collection", "immutable", "--split", "all",
            "--llm-mode", "configured", "--max-llm-attempts", str(max_attempts),
        ]
        if resume:
            argv.append("--resume")
        return argv

    def test_main_full_historical_budget_skips_preflight_with_zero_calls(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            turns, output, manifest = root / "turns.jsonl", root / "out.jsonl", root / "manifest.json"
            turns.write_text(
                json.dumps({"case_id": "c", "turn_id": "t", "turn_index": 1, "split": "dev"}) + "\n",
                encoding="utf-8",
            )
            output.write_text("", encoding="utf-8")
            manifest.write_text(json.dumps({
                "llm_attempt_budget": {"attempts_consumed": 5, "output_turn_attempts": 0},
            }), encoding="utf-8")
            intent, advice = MainFakeClient(), MainFakeClient()
            preflight = mock.Mock()
            with (
                mock.patch.object(sys, "argv", self._budget_main_argv(
                    turns, output, manifest, max_attempts=5, resume=True,
                )),
                mock.patch.object(capture_runner, "load_project_environment"),
                mock.patch.object(capture_runner, "DeepSeekClient", return_value=intent),
                mock.patch.object(AutoInsuranceReActAgent, "_default_advice_llm", return_value=advice),
                mock.patch.object(capture_runner, "TwoStageRetriever", MainFakeRetriever),
                mock.patch.object(capture_runner, "resolve_collection_binding", return_value={"collection": "immutable"}),
                mock.patch.object(capture_runner, "validate_resume_binding"),
                mock.patch.object(capture_runner, "require_llm_preflight", preflight),
            ):
                self.assertEqual(4, capture_runner.main())
            preflight.assert_not_called()
            saved = json.loads(manifest.read_text(encoding="utf-8"))
            self.assertEqual("llm_attempt_budget_exhausted", saved["status"])
            self.assertEqual(5, saved["llm_attempt_budget"]["attempts_consumed"])

    def test_main_one_remaining_attempt_reserves_preflight_and_never_runs_turn(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            turns, output, manifest = root / "turns.jsonl", root / "out.jsonl", root / "manifest.json"
            turns.write_text(
                json.dumps({"case_id": "c", "turn_id": "t", "turn_index": 1, "split": "dev"}) + "\n",
                encoding="utf-8",
            )
            intent, advice = MainFakeClient(), MainFakeClient()
            preflight = mock.Mock(return_value={"passed": True, "attempt_count": 1})
            capture = mock.Mock()
            with (
                mock.patch.object(sys, "argv", self._budget_main_argv(
                    turns, output, manifest, max_attempts=1,
                )),
                mock.patch.object(capture_runner, "load_project_environment"),
                mock.patch.object(capture_runner, "DeepSeekClient", return_value=intent),
                mock.patch.object(AutoInsuranceReActAgent, "_default_advice_llm", return_value=advice),
                mock.patch.object(capture_runner, "TwoStageRetriever", MainFakeRetriever),
                mock.patch.object(capture_runner, "resolve_collection_binding", return_value={"collection": "immutable"}),
                mock.patch.object(capture_runner, "require_llm_preflight", preflight),
                mock.patch.object(capture_runner, "capture_turn", capture),
            ):
                self.assertEqual(4, capture_runner.main())
            preflight.assert_called_once_with(intent)
            capture.assert_not_called()
            saved = json.loads(manifest.read_text(encoding="utf-8"))
            self.assertEqual(1, saved["llm_attempt_budget"]["attempts_consumed"])
            self.assertEqual(1, saved["llm_attempt_budget"]["preflight_reservations"])

    def test_main_preflight_crash_reservation_blocks_resume_from_recalling(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            turns, output, manifest = root / "turns.jsonl", root / "out.jsonl", root / "manifest.json"
            turns.write_text(
                json.dumps({"case_id": "c", "turn_id": "t", "turn_index": 1, "split": "dev"}) + "\n",
                encoding="utf-8",
            )
            intent, advice = MainFakeClient(), MainFakeClient()
            crashing_preflight = mock.Mock(side_effect=KeyboardInterrupt("simulated crash"))
            common_patches = (
                mock.patch.object(capture_runner, "load_project_environment"),
                mock.patch.object(capture_runner, "DeepSeekClient", return_value=intent),
                mock.patch.object(AutoInsuranceReActAgent, "_default_advice_llm", return_value=advice),
                mock.patch.object(capture_runner, "TwoStageRetriever", MainFakeRetriever),
                mock.patch.object(capture_runner, "resolve_collection_binding", return_value={"collection": "immutable"}),
            )
            with mock.patch.object(sys, "argv", self._budget_main_argv(
                turns, output, manifest, max_attempts=1,
            )), common_patches[0], common_patches[1], common_patches[2], common_patches[3], common_patches[4], mock.patch.object(
                capture_runner, "require_llm_preflight", crashing_preflight,
            ):
                with self.assertRaises(KeyboardInterrupt):
                    capture_runner.main()
            reserved = json.loads(manifest.read_text(encoding="utf-8"))
            self.assertEqual("preflight_reserved", reserved["status"])
            self.assertEqual(1, reserved["llm_attempt_budget"]["attempts_consumed"])

            resumed_intent, resumed_advice = MainFakeClient(), MainFakeClient()
            resumed_preflight = mock.Mock()
            with (
                mock.patch.object(sys, "argv", self._budget_main_argv(
                    turns, output, manifest, max_attempts=1, resume=True,
                )),
                mock.patch.object(capture_runner, "load_project_environment"),
                mock.patch.object(capture_runner, "DeepSeekClient", return_value=resumed_intent),
                mock.patch.object(AutoInsuranceReActAgent, "_default_advice_llm", return_value=resumed_advice),
                mock.patch.object(capture_runner, "TwoStageRetriever", MainFakeRetriever),
                mock.patch.object(capture_runner, "resolve_collection_binding", return_value={"collection": "immutable"}),
                mock.patch.object(capture_runner, "require_llm_preflight", resumed_preflight),
            ):
                self.assertEqual(4, capture_runner.main())
            resumed_preflight.assert_not_called()

    def test_capture_schema_failure_code_has_independent_allowlist(self) -> None:
        valid = capture_runner.sanitize_llm_evidence({
            "fallback_reason": "advice_schema_invalid", "schema_failure_code": "keys",
        })
        self.assertEqual(valid["schema_failure_code"], "keys")
        claims_boundary = capture_runner.sanitize_llm_evidence({
            "fallback_reason": "advice_schema_invalid", "schema_failure_code": "claims_boundary",
        })
        self.assertEqual(claims_boundary["schema_failure_code"], "claims_boundary")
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

    def test_preflight_uses_the_effective_intent_client_timeout(self) -> None:
        payload = {
            "id": "request-preflight-timeout", "model": "deepseek-chat",
            "choices": [{"message": {"content": json.dumps({
                "intent": "knowledge_qa", "confidence": 0.99,
                "entities": {}, "requires_confirmation": False,
            })}}],
        }
        client = DeepSeekClient(config(timeout_seconds=17.25))
        with mock.patch(
            "services.agent.agent_core.llm.urllib.request.urlopen",
            return_value=DummyResponse(json.dumps(payload).encode("utf-8")),
        ) as request:
            evidence = capture_runner.require_llm_preflight(client)
        self.assertTrue(evidence["passed"])
        self.assertEqual(17.25, request.call_args.kwargs["timeout"])

    def test_resume_binding_and_overwrite_are_fail_closed(self) -> None:
        expected = {
            "collection": "immutable", "require_real_llm": True,
            "intent_llm_timeout_seconds": 15.0,
            "advice_llm_timeout_seconds": 19.125,
        }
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
        for field in ("intent_llm_timeout_seconds", "advice_llm_timeout_seconds"):
            with self.subTest(field=field), self.assertRaisesRegex(
                ValueError, "resume_manifest_binding_mismatch",
            ):
                capture_runner.validate_resume_binding(
                    {"run_binding": {**expected, field: 5.0}}, expected,
                    require_real_llm=True, legacy={},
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

    def test_rag_policy_binding_rejects_pre_policy_resume(self) -> None:
        expected = {
            "collection": "immutable",
            "rag_query_policy_version": capture_runner.RAG_QUERY_POLICY_VERSION,
            "rag_relevance_policy_version": capture_runner.RAG_RELEVANCE_POLICY_VERSION,
            "rag_candidate_k": capture_runner.AGENT_RAG_CANDIDATE_K,
            "rag_top_n": capture_runner.AGENT_RAG_TOP_N,
        }
        prior = {"run_binding": {"collection": "immutable"}}
        with self.assertRaisesRegex(ValueError, "resume_manifest_binding_mismatch"):
            capture_runner.validate_resume_binding(
                prior, expected, require_real_llm=False, legacy={},
            )

    def test_query_focus_binding_reads_actual_environment_boolean(self) -> None:
        for value, expected in (("0", False), ("false", False), ("off", False), ("1", True)):
            with self.subTest(value=value), mock.patch.dict(os.environ, {"RAG_QUERY_FOCUS_V1": value}):
                self.assertIs(expected, capture_runner.query_focus_enabled())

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

    def test_resume_attempt_budget_preserves_partial_case_and_preflights_without_double_count(self) -> None:
        # Previous run: 70 retained turns + one failed partial-case turn + one
        # preflight = 72 real external attempts.
        raw_frozen = [
            {
                "case_id": f"case-{index}", "llm_layer": "configured_real",
                "llm_invocations": [{"attempted": True, "attempt_count": 1}],
            }
            for index in range(71)
        ]
        prior = {"llm_attempt_budget": {
            "attempts_consumed": 72,
            "output_turn_attempts": 71,
            "preflight_included": True,
            "discarded_partial_attempts_preserved": True,
        }}
        historical = capture_runner.resume_attempt_baseline(prior, raw_frozen)
        self.assertEqual(72, historical)

        # Resume drops the failed case from output, but its old call remains a
        # consumed cost. The new process preflight adds exactly one; retained
        # rows are not added for a second time.
        retained = raw_frozen[:70]

        class CurrentIntentClient:
            invocation_history = [{"attempt_count": 1}]

        current = CurrentIntentClient()
        self.assertEqual(70, capture_runner.aggregate_llm(retained)["attempts"])
        self.assertEqual(1, capture_runner.client_history_attempts((current, current)))
        self.assertEqual(73, historical + capture_runner.client_history_attempts((current, current)))

    def test_resume_attempt_budget_supports_legacy_manifest_and_atomic_output_delta(self) -> None:
        rows = [{
            "llm_layer": "configured_real",
            "llm_invocations": [{"attempted": True, "attempt_count": 1}],
        } for _ in range(3)]
        legacy = {"llm_preflight": {"attempt_count": 1}}
        self.assertEqual(4, capture_runner.resume_attempt_baseline(legacy, rows))

        prior = {"llm_attempt_budget": {
            "attempts_consumed": 3, "output_turn_attempts": 2,
        }}
        # The third row was atomically written immediately before a crash and
        # therefore was absent from the last manifest budget snapshot.
        self.assertEqual(4, capture_runner.resume_attempt_baseline(prior, rows))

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
