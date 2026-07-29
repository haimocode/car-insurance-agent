from __future__ import annotations

import json
import math
import os
import re
import socket
import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass
from time import perf_counter
from typing import Any
from urllib.parse import urlsplit


OFFICIAL_DEEPSEEK_HOST = "api.deepseek.com"
_SAFE_VALUE = re.compile(r"^[A-Za-z0-9._:/-]{1,128}$")
_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_PLACEHOLDER_KEYS = {
    "changeme", "deepseek_api_key", "deepseek-api-key", "placeholder",
    "replace-me", "replace_me", "sk-your-key-here", "your-api-key",
}


@dataclass(frozen=True)
class LLMConfig:
    provider: str
    api_key: str
    base_url: str
    model: str
    timeout_seconds: float = 15.0

    @classmethod
    def from_env(cls) -> "LLMConfig":
        raw_timeout = os.getenv("LLM_TIMEOUT_SECONDS", "15")
        try:
            timeout = float(raw_timeout)
        except (TypeError, ValueError):
            timeout = math.nan
        return cls(
            provider=os.getenv("LLM_PROVIDER", "deepseek"),
            api_key=os.getenv("DEEPSEEK_API_KEY", ""),
            base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
            model=os.getenv("DEEPSEEK_MODEL", "deepseek-chat"),
            timeout_seconds=timeout,
        )

    @property
    def safe_base_host(self) -> str:
        try:
            return (urlsplit(self.base_url).hostname or "").lower()
        except ValueError:
            return ""

    def validation_error(self, *, allowed_hosts: set[str] | None = None) -> str:
        if self.provider != "deepseek":
            return "invalid_provider"
        key = self.api_key
        lowered_key = key.strip().lower()
        if not key:
            return "missing_api_key"
        if (
            key != key.strip() or any(character.isspace() for character in key)
            or not key.startswith("sk-") or len(key) < 20
            or lowered_key in _PLACEHOLDER_KEYS or "your" in lowered_key
            or "placeholder" in lowered_key or "replace" in lowered_key
        ):
            return "invalid_api_key"
        if not isinstance(self.timeout_seconds, (int, float)) or not math.isfinite(float(self.timeout_seconds)):
            return "invalid_timeout"
        if not 0 < float(self.timeout_seconds) <= 120:
            return "invalid_timeout"
        if not self.model or not _SAFE_VALUE.fullmatch(self.model):
            return "invalid_model"
        try:
            parsed = urlsplit(self.base_url)
            port = parsed.port
        except ValueError:
            return "invalid_endpoint"
        if (
            parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or parsed.path not in {"", "/"}
            or port not in {None, 443}
        ):
            return "invalid_endpoint"
        hosts = {OFFICIAL_DEEPSEEK_HOST}
        if allowed_hosts:
            hosts.update(host.lower().strip(".") for host in allowed_hosts if host)
        if parsed.hostname.lower().strip(".") not in hosts:
            return "endpoint_host_not_allowed"
        return ""

    def require_valid(self, *, allowed_hosts: set[str] | None = None) -> None:
        error = self.validation_error(allowed_hosts=allowed_hosts)
        if error:
            raise ValueError(error)


class DeepSeekClient:
    """Small DeepSeek client with secret-free, structured invocation evidence.

    ``schema_valid`` deliberately remains false after JSON parsing. The business
    caller owns its schema and changes the evidence only after validating it.
    """

    def __init__(self, config: LLMConfig | None = None) -> None:
        self.config = config or LLMConfig.from_env()
        self.invocation_history: list[dict[str, object]] = []
        self.last_invocation: dict[str, object] = self._evidence(
            attempted=False, fallback_reason="not_called",
        )

    @staticmethod
    def allowed_hosts_from_env() -> set[str]:
        raw = os.getenv("DEEPSEEK_ALLOWED_HOSTS", "")
        return {part.strip().lower() for part in raw.split(",") if part.strip()}

    def validate_config(self, *, strict: bool = False) -> str:
        error = self.config.validation_error(allowed_hosts=self.allowed_hosts_from_env())
        if strict and error:
            raise ValueError(error)
        return error

    def _evidence(self, **updates: object) -> dict[str, object]:
        provider = self.config.provider if _SAFE_VALUE.fullmatch(self.config.provider or "") else "invalid"
        model = self.config.model if _SAFE_VALUE.fullmatch(self.config.model or "") else "invalid"
        base: dict[str, object] = {
            "enabled": self.enabled, "attempted": False, "success": False,
            "provider": provider, "model": model,
            "base_host": self.config.safe_base_host,
            "latency_ms": 0.0, "parsed": False, "schema_valid": False,
            "fallback_reason": "", "schema_failure_code": "", "http_status": None,
            "attempt_count": 0, "retry_count": 0,
            "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0,
            "request_id": "", "response_model": "",
        }
        base.update(updates)
        return base

    def _set_evidence(self, **updates: object) -> None:
        evidence = self._evidence(**updates)
        self.last_invocation = evidence
        self.invocation_history.append(evidence)

    @property
    def enabled(self) -> bool:
        return not bool(self.config.validation_error(allowed_hosts=self.allowed_hosts_from_env()))

    @staticmethod
    def _safe_identifier(value: Any) -> str:
        text = str(value or "")
        return text if _SAFE_REQUEST_ID.fullmatch(text) else ""

    @staticmethod
    def _usage(data: Any) -> dict[str, int]:
        raw = data.get("usage") if isinstance(data, dict) else None
        if not isinstance(raw, dict):
            raw = {}
        result: dict[str, int] = {}
        for output, source in (
            ("prompt_tokens", "prompt_tokens"),
            ("completion_tokens", "completion_tokens"),
            ("total_tokens", "total_tokens"),
        ):
            value = raw.get(source, 0)
            result[output] = value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0
        return result

    @staticmethod
    def _network_reason(error: BaseException) -> str:
        reason: Any = error.reason if isinstance(error, urllib.error.URLError) else error
        seen: set[int] = set()
        while isinstance(reason, BaseException) and id(reason) not in seen:
            seen.add(id(reason))
            if getattr(reason, "winerror", None) == 10013:
                return "network_permission_denied"
            if isinstance(reason, (socket.timeout, TimeoutError)):
                return "timeout"
            if isinstance(reason, ssl.SSLError):
                return "tls_error"
            if isinstance(reason, socket.gaierror):
                return "dns_error"
            nested = getattr(reason, "reason", None)
            if nested is None or nested is reason:
                break
            reason = nested
        return "network_error"

    @staticmethod
    def _http_reason(status: int) -> str:
        if status in {401, 402, 403, 429}:
            return f"http_{status}"
        if 500 <= status <= 599:
            return "http_5xx"
        return "http_error"

    def _request(self, payload: dict[str, Any]) -> tuple[dict[str, Any] | None, float]:
        config_error = self.validate_config()
        if config_error:
            self._set_evidence(fallback_reason=config_error)
            return None, 0.0
        started = perf_counter()
        request = urllib.request.Request(
            url=f"{self.config.base_url.rstrip('/')}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.config.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.config.timeout_seconds) as response:
                raw_bytes = response.read()
                response_request_id = self._safe_identifier(
                    response.headers.get("x-request-id", "") if response.headers else ""
                )
        except urllib.error.HTTPError as error:
            latency = round((perf_counter() - started) * 1000, 3)
            status = int(error.code) if isinstance(error.code, int) else None
            self._set_evidence(
                attempted=True, attempt_count=1, latency_ms=latency,
                http_status=status, fallback_reason=self._http_reason(status or 0),
            )
            return None, latency
        except (urllib.error.URLError, OSError, TimeoutError) as error:
            latency = round((perf_counter() - started) * 1000, 3)
            self._set_evidence(
                attempted=True, attempt_count=1, latency_ms=latency,
                fallback_reason=self._network_reason(error),
            )
            return None, latency
        latency = round((perf_counter() - started) * 1000, 3)
        try:
            raw = raw_bytes.decode("utf-8")
            data = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._set_evidence(
                attempted=True, attempt_count=1, latency_ms=latency,
                http_status=200, fallback_reason="invalid_response_json",
                request_id=response_request_id,
            )
            return None, latency
        if not isinstance(data, dict):
            self._set_evidence(
                attempted=True, attempt_count=1, latency_ms=latency,
                http_status=200, fallback_reason="invalid_response_json",
                request_id=response_request_id,
            )
            return None, latency
        request_id = self._safe_identifier(data.get("id")) or response_request_id
        response_model = self._safe_identifier(data.get("model"))
        common = {
            "attempted": True, "attempt_count": 1, "latency_ms": latency,
            "http_status": 200, "request_id": request_id,
            "response_model": response_model, **self._usage(data),
        }
        # Success is recorded by complete/complete_json after validating the
        # response envelope and, for JSON mode, the assistant JSON syntax.
        self.last_invocation = self._evidence(**common)
        return data, latency

    @staticmethod
    def _content(data: dict[str, Any]) -> str:
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            return ""
        message = choices[0].get("message")
        if not isinstance(message, dict):
            return ""
        value = message.get("content")
        return value.strip() if isinstance(value, str) else ""

    def _finish_from_pending(self, **updates: object) -> None:
        pending = dict(self.last_invocation)
        pending.update(updates)
        self.last_invocation = pending
        self.invocation_history.append(pending)

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        payload = {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.2,
        }
        data, _ = self._request(payload)
        if data is None:
            return ""
        content = self._content(data)
        self._finish_from_pending(
            success=bool(content), fallback_reason="" if content else "empty_response",
        )
        return content

    def complete_json(self, system_prompt: str, user_prompt: str) -> dict | None:
        payload = {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0,
            "response_format": {"type": "json_object"},
        }
        data, _ = self._request(payload)
        if data is None:
            return None
        content = self._content(data)
        if not content:
            self._finish_from_pending(fallback_reason="empty_response")
            return None
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            self._finish_from_pending(fallback_reason="invalid_assistant_json")
            return None
        if not isinstance(parsed, dict):
            self._finish_from_pending(parsed=True, fallback_reason="invalid_json_type")
            return None
        self._finish_from_pending(
            success=True, parsed=True, schema_valid=False, fallback_reason="",
        )
        return parsed
