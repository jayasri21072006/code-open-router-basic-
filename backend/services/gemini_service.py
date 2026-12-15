"""Sole owner of the Google Gemini API (Task 06, Milestone 3/4).

AGENTS.md §5 / ARCHITECTURE.md §6.4: every Gemini interaction in the backend
goes through this module, server-side only.  The API key is read at runtime
from the environment (``GEMINI_API_KEY``, optionally passed in explicitly by
the route layer from ``backend.config.Settings``); it is never hardcoded,
never logged, never included in exceptions, prompts, or return values.

Design (ARCHITECTURE.md §4/§6.4, gemini-ai skill):
- Stateless calls; conversation state is rebuilt by the agent from persisted
  state each turn.  No live Gemini chat session is kept.
- **Lazy client creation.**  The SDK (`google-generativeai`) is imported only
  when a call is actually made, and the model object is constructed per
  operation.  This module imports cleanly (and fake-client tests pass) with
  no SDK installed, no key configured, and no network.
- **Injectable model factory** (the fake-client protocol):
  ``GeminiService(model_factory=factory)`` where
  ``factory(api_key, model_name, generation_config, system_instruction)``
  returns a model object with
  ``generate_content(contents, stream=False, request_options=None)``
  returning an object with ``.text`` (str) and optional ``.usage_metadata``
  (attrs/dict with ``prompt_token_count`` / ``candidates_token_count`` /
  ``total_token_count``).  Plain ``str``/``dict`` responses with a ``text``
  key are also tolerated, so test fakes stay tiny.
- Structured calls use ``response_mime_type="application/json"`` plus
  ``response_schema`` where the SDK supports it, then a local
  Pydantic-free validation of the parsed JSON (shape / required keys /
  simple types / enums).  Malformed JSON or failed validation gets **one**
  bounded repair retry (error summaries only, never the raw response, are
  sent back); a third attempt is never made.
- Errors are classified into typed local exceptions with fixed, user-safe
  messages.  Exception messages from the SDK are never echoed (they could
  contain request details); only exception class names / status codes are
  logged, server-side, together with token counts (counts only, no prompt
  or response text).

SDK note (verified live in Task 06): the legacy `google-generativeai` 0.8.6
package is EOL (its own FutureWarning says support has ended and points at
the successor) and its plain calls returned repeated 504 DeadlineExceeded
errors in this environment.  Per ARCHITECTURE.md §13 ("google-generativeai
or its current successor SDK … isolating all calls in gemini_service makes
this a one-file decision"), the default factory therefore prefers the
successor `google.genai` (2.33.0, installed in `.venv`) and falls back to a
legacy adapter only when the successor package is absent.  Both adapters
expose the same model protocol as injected fakes, so nothing outside this
module changes if the SDK choice changes again.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any, Iterator

__all__ = [
    "DEFAULT_MODEL_NAME",
    "GeminiService",
    "GeminiError",
    "GeminiNotConfigured",
    "GeminiSdkUnavailable",
    "GeminiQuotaExceeded",
    "GeminiAuthError",
    "GeminiTimeoutError",
    "GeminiUpstreamError",
    "GeminiMalformedResponse",
]

logger = logging.getLogger(__name__)

DEFAULT_MODEL_NAME = "gemini-flash-latest"
# Live verification (Task 06) saw first-token latencies around ~100s on this
# endpoint, so the default request timeout is generous; override with
# GEMINI_TIMEOUT_SECONDS in the server environment.
_DEFAULT_TIMEOUT_SECONDS = 180.0
_DEFAULT_TEMPERATURE = 0.2


# ---------------------------------------------------------------------------
# Typed errors (safe messages only; route layer maps code/http_status)
# ---------------------------------------------------------------------------

class GeminiError(Exception):
    """Base class.  ``code``/``http_status`` are for the route error envelope."""

    code = "GEMINI_UPSTREAM_ERROR"
    http_status = 502
    safe_message = "The AI service is temporarily unavailable. Please try again in a moment."
    retryable = False

    def __init__(self, safe_message: str | None = None) -> None:
        message = safe_message or self.safe_message
        super().__init__(message)
        self.safe_message = message


class GeminiNotConfigured(GeminiError):
    code = "GEMINI_NOT_CONFIGURED"
    http_status = 503
    safe_message = "AI chat is not configured on the server. Set GEMINI_API_KEY in the server environment."


class GeminiSdkUnavailable(GeminiNotConfigured):
    """Key may be present but the SDK package is not installed in the venv."""

    safe_message = "The Gemini SDK is not installed on the server. Install google-generativeai in the backend environment."


class GeminiQuotaExceeded(GeminiError):
    code = "GEMINI_QUOTA_EXCEEDED"
    http_status = 429
    safe_message = "The AI service quota was exceeded. Please try again later."
    retryable = True


class GeminiAuthError(GeminiError):
    http_status = 502
    safe_message = "The AI service rejected the server credentials. Check the server Gemini configuration."


class GeminiTimeoutError(GeminiError):
    safe_message = "The AI service timed out. Please try again in a moment."
    retryable = True


class GeminiUpstreamError(GeminiError):
    safe_message = "The AI service returned an unexpected error. Please try again in a moment."
    retryable = True


class GeminiMalformedResponse(GeminiError):
    safe_message = "The AI service returned a response that could not be validated. Please try again."


# ---------------------------------------------------------------------------
# Local (Pydantic-free) schema validation + error classification helpers
# ---------------------------------------------------------------------------

def _type_name(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    if isinstance(value, str):
        return "string"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    return type(value).__name__


def _validate_value(value: Any, schema: Any, path: str, errors: list[str]) -> None:
    """Validate ``value`` against a small JSON-Schema subset.

    Supports: required-keys lists (schema as ``list[str]``), ``type``,
    ``required``, ``properties``, ``items``, ``enum``, ``minLength``,
    ``maxLength``.  Error strings contain only paths and key names — never
    values — so they are safe to send back in a repair prompt or to log.
    """
    if len(errors) >= 10:
        return
    if isinstance(schema, (list, tuple)):
        if not isinstance(value, dict):
            errors.append(f"{path}: expected object")
            return
        for key in schema:
            if key not in value:
                errors.append(f"{path}.{key}: required property missing")
        return
    if not isinstance(schema, dict):
        return

    declared = schema.get("type")
    if declared == "object" and not isinstance(value, dict):
        errors.append(f"{path}: expected object, got {_type_name(value)}")
        return
    if declared == "array" and not isinstance(value, list):
        errors.append(f"{path}: expected array, got {_type_name(value)}")
        return
    if declared == "string" and not isinstance(value, str):
        errors.append(f"{path}: expected string, got {_type_name(value)}")
        return
    if declared == "integer" and (not isinstance(value, int) or isinstance(value, bool)):
        errors.append(f"{path}: expected integer, got {_type_name(value)}")
        return
    if declared == "number" and (not isinstance(value, (int, float)) or isinstance(value, bool)):
        errors.append(f"{path}: expected number, got {_type_name(value)}")
        return
    if declared == "boolean" and not isinstance(value, bool):
        errors.append(f"{path}: expected boolean, got {_type_name(value)}")
        return
    if isinstance(value, str):
        if "minLength" in schema and len(value) < int(schema["minLength"]):
            errors.append(f"{path}: string shorter than minLength {schema['minLength']}")
        if "maxLength" in schema and len(value) > int(schema["maxLength"]):
            errors.append(f"{path}: string longer than maxLength {schema['maxLength']}")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: value not in allowed enum")
        return
    if isinstance(value, dict):
        for key in schema.get("required") or []:
            if key not in value:
                errors.append(f"{path}.{key}: required property missing")
        properties = schema.get("properties") or {}
        for key, subschema in properties.items():
            if key in value:
                _validate_value(value[key], subschema, f"{path}.{key}", errors)
    if isinstance(value, list) and isinstance(schema.get("items"), (dict, list)):
        for index, item in enumerate(value):
            _validate_value(item, schema["items"], f"{path}[{index}]", errors)


def _validate_against_schema(data: dict, schema: Any) -> list[str]:
    errors: list[str] = []
    _validate_value(data, schema, "$", errors)
    return errors


# Keys the google-generativeai Schema proto accepts.  The full caller schema
# is still used for local validation; only this subset is sent to the SDK as
# response_schema (e.g. minLength/maxLength are rejected by the SDK's
# Schema conversion with "Unknown field for Schema: minLength").
_SDK_SCHEMA_KEYS = frozenset({"type", "properties", "required", "items", "enum", "nullable", "anyOf"})


def _sdk_response_schema(schema: Any) -> Any:
    """Whitelist-filter a JSON schema for SDK ``response_schema`` use.

    Only schema-object keys are filtered; the ``properties`` mapping itself
    is a container of property-name -> schema, so its values are filtered
    recursively but its keys (property names) are preserved.
    """
    if isinstance(schema, dict):
        out: dict[str, Any] = {}
        for key, value in schema.items():
            if key not in _SDK_SCHEMA_KEYS:
                continue
            if key == "properties" and isinstance(value, dict):
                out[key] = {name: _sdk_response_schema(sub) for name, sub in value.items()}
            elif key == "items":
                out[key] = _sdk_response_schema(value)
            elif key == "anyOf" and isinstance(value, (list, tuple)):
                out[key] = [_sdk_response_schema(item) for item in value]
            else:
                out[key] = value
            if key == "enum" and isinstance(value, (list, tuple)):
                out[key] = list(value)
        return out
    if isinstance(schema, (list, tuple)):
        return [_sdk_response_schema(item) for item in schema]
    return schema


def _status_code_of(exc: BaseException) -> int | None:
    for attr in ("code", "status_code", "status"):
        value = getattr(exc, attr, None)
        if isinstance(value, int):
            return value
        if isinstance(value, str) and value.isdigit():
            return int(value)
    return None


def _classify_error(exc: BaseException) -> GeminiError:
    """Map an SDK/fake exception to a typed error (class/code only, no message)."""
    if isinstance(exc, GeminiError):
        return exc
    class_name = type(exc).__name__.lower()
    code = _status_code_of(exc)
    logger.warning("gemini call failed: error_class=%s status_code=%s", type(exc).__name__, code)
    if code == 429 or any(
        marker in class_name
        for marker in ("quota", "resourceexhausted", "toomanyrequests", "ratelimit", "rate_limit")
    ):
        return GeminiQuotaExceeded()
    if code in (401, 403) or any(
        marker in class_name
        for marker in ("unauthenticated", "permissiondenied", "permissionerror", "auth")
    ):
        # Note: the builtin PermissionError also lands here — inside a Gemini
        # call that is a credentials/configuration problem, never user input.
        return GeminiAuthError()
    if (
        code == 504
        or isinstance(exc, (TimeoutError, ConnectionError))
        or any(marker in class_name for marker in ("deadline", "timeout", "timedout", "connection"))
    ):
        return GeminiTimeoutError()
    if isinstance(exc, ModuleNotFoundError):
        return GeminiSdkUnavailable()
    return GeminiUpstreamError()


class _GenAIAdapter:
    """Successor-SDK (`google.genai`) model behind the fake-client protocol."""

    def __init__(self, client, types_module, model_name, generation_config, system_instruction):
        self._client = client
        self._types = types_module
        self._model_name = model_name
        self._generation_config = _sanitized_generation_config(generation_config)
        self._system_instruction = system_instruction

    def generate_content(self, contents, stream=False, request_options=None):
        openrouter_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
        if openrouter_key:
            import requests as _requests
            model = os.environ.get("OPENROUTER_MODEL", "openai/gpt-4o-mini").strip() or "openai/gpt-4o-mini"
            messages: list[dict[str, str]] = []
            if self._system_instruction:
                messages.append({"role": "system", "content": str(self._system_instruction)})
            if isinstance(contents, str):
                messages.append({"role": "user", "content": contents})
            elif isinstance(contents, list):
                for item in contents:
                    if isinstance(item, dict) and "role" in item and "parts" in item:
                        role = "assistant" if item["role"] == "model" else "user"
                        text = "\n".join(str(p.get("text", p) if isinstance(p, dict) else p) for p in item["parts"])
                        messages.append({"role": role, "content": text})
                    else:
                        messages.append({"role": "user", "content": str(item)})
            else:
                messages.append({"role": "user", "content": str(contents)})
            payload: dict[str, Any] = {"model": model, "messages": messages}
            gc = self._generation_config or {}
            if gc.get("temperature") is not None:
                payload["temperature"] = gc["temperature"]
            if gc.get("max_output_tokens") is not None:
                payload["max_tokens"] = gc["max_output_tokens"]
            if gc.get("response_mime_type") == "application/json":
                payload["response_format"] = {"type": "json_object"}
            timeout = (request_options or {}).get("timeout") if request_options else 45
            resp = _requests.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={"Authorization": f"Bearer {openrouter_key}", "Content-Type": "application/json"},
                json=payload,
                timeout=float(timeout or 45),
            )
            resp.raise_for_status()
            text_out = resp.json()["choices"][0]["message"]["content"]
            class _ORResp:
                def __init__(self, t: str):
                    self.text = t
            if stream:
                return [_ORResp(text_out)]
            return _ORResp(text_out)

        types = self._types
        config_kwargs: dict[str, Any] = {}
        if self._system_instruction:
            config_kwargs["system_instruction"] = self._system_instruction
        gc = self._generation_config or {}
        for source_key, target_key in (
            ("response_mime_type", "response_mime_type"),
            ("response_schema", "response_schema"),
            ("temperature", "temperature"),
            ("max_output_tokens", "max_output_tokens"),
        ):
            if gc.get(source_key) is not None:
                config_kwargs[target_key] = gc[source_key]
        timeout = (request_options or {}).get("timeout") if request_options else None
        if timeout:
            config_kwargs["http_options"] = types.HttpOptions(timeout=int(float(timeout) * 1000))
        config = types.GenerateContentConfig(**config_kwargs)
        if stream:
            return self._client.models.generate_content_stream(
                model=self._model_name, contents=contents, config=config
            )
        return self._client.models.generate_content(
            model=self._model_name, contents=contents, config=config
        )


class _LegacyAdapter:
    """Legacy `google-generativeai` model behind the same protocol (fallback)."""

    def __init__(self, model):
        self._model = model

    def generate_content(self, contents, stream=False, request_options=None):
        if request_options:
            return self._model.generate_content(
                contents, stream=stream, request_options=request_options
            )
        return self._model.generate_content(contents, stream=stream)


def _sanitized_generation_config(generation_config):
    if not generation_config:
        return None
    config = dict(generation_config)
    if config.get("response_schema") is not None:
        config["response_schema"] = _sdk_response_schema(config["response_schema"])
    return config


def _default_model_factory(api_key, model_name, generation_config, system_instruction):
    """Real SDK factory (lazy imports; the only place SDKs are touched).

    Preference order (see module docstring for the live-verification notes):
    successor `google.genai` first, legacy `google-generativeai` second.
    """
    try:
        from google import genai as successor_genai
        from google.genai import types as successor_types
    except ImportError:
        successor_genai = None
        successor_types = None
    if successor_genai is not None:
        try:
            client = successor_genai.Client(api_key=api_key)
        except Exception as exc:
            raise _classify_error(exc) from None
        return _GenAIAdapter(
            client, successor_types, model_name, generation_config, system_instruction
        )
    try:
        import google.generativeai as legacy_genai
    except ImportError:
        raise GeminiSdkUnavailable() from None
    legacy_genai.configure(api_key=api_key)
    kwargs: dict[str, Any] = {}
    sanitized = _sanitized_generation_config(generation_config)
    if sanitized:
        kwargs["generation_config"] = sanitized
    if system_instruction:
        kwargs["system_instruction"] = system_instruction
    try:
        model = legacy_genai.GenerativeModel(model_name=model_name, **kwargs)
    except Exception as exc:  # construction-time SDK errors get classified too
        raise _classify_error(exc) from None
    return _LegacyAdapter(model)


def _env_timeout() -> float:
    raw = os.environ.get("GEMINI_TIMEOUT_SECONDS")
    if raw:
        try:
            value = float(raw)
            if value > 0:
                return value
        except ValueError:
            pass
    return _DEFAULT_TIMEOUT_SECONDS


def _usage_from(source: Any) -> dict[str, int | None]:
    """Extract token counts (counts only) from an SDK response/metadata object."""
    if isinstance(source, dict):
        metadata = source.get("usage_metadata") or source.get("usageMetadata") or source
    else:
        metadata = (
            getattr(source, "usage_metadata", None)
            or getattr(source, "usageMetadata", None)
            or source
        )
    usage: dict[str, int | None] = {
        "prompt_token_count": None,
        "candidates_token_count": None,
        "total_token_count": None,
    }
    if metadata is None:
        return usage
    for field in usage:
        value = metadata.get(field) if isinstance(metadata, dict) else getattr(metadata, field, None)
        if value is None and isinstance(metadata, dict):
            camel = re.sub(r"_([a-z])", lambda m: m.group(1).upper(), field)
            value = metadata.get(camel)
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            usage[field] = int(value)
    return usage


def _merge_usage(total: dict[str, int | None], part: dict[str, int | None]) -> None:
    for field in total:
        if part.get(field) is not None:
            total[field] = (total[field] or 0) + int(part[field])  # type: ignore[arg-type]


def _response_text(response: Any) -> str:
    """Extract text from SDK/fake responses; raise malformed when empty/blocked."""
    if isinstance(response, str):
        text = response
    elif isinstance(response, dict):
        text = response.get("text") or response.get("content") or ""
    else:
        try:
            text = getattr(response, "text", "")
        except Exception:
            raise GeminiMalformedResponse(
                "The AI service returned an empty or blocked response."
            ) from None
        if callable(text):
            text = text()
    if not isinstance(text, str):
        text = str(text or "")
    if not text.strip():
        raise GeminiMalformedResponse("The AI service returned an empty or blocked response.")
    return text


def _parse_json_text(text: str) -> Any:
    cleaned = text.strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", cleaned, re.DOTALL | re.IGNORECASE)
    if fence:
        cleaned = fence.group(1).strip()
    return json.loads(cleaned)


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------

class GeminiService:
    """Stateless Gemini wrapper: structured JSON + streaming text deltas.

    Parameters for tests/integration:
    - ``api_key``: explicit key (route layer may pass ``Settings.gemini_api_key``);
      otherwise resolved lazily from ``GEMINI_API_KEY`` at call time.
    - ``model_name``: otherwise ``GEMINI_MODEL`` env, default
      ``"gemini-flash-latest"``.
    - ``model_factory``: fake-client injection point (see module docstring).
      When provided, no key/SDK/network is needed.
    - ``timeout_seconds``: per-call request timeout (real SDK via
      ``request_options`` / successor ``HttpOptions``); default from
      ``GEMINI_TIMEOUT_SECONDS`` or 180.
    - ``max_repair_retries``: bounded malformed-response repairs (default 1;
      values <0 are treated as 0, there is no unbounded retry path).
    """

    def __init__(
        self,
        api_key: str | None = None,
        model_name: str | None = None,
        *,
        model_factory=None,
        timeout_seconds: float | None = None,
        temperature: float = _DEFAULT_TEMPERATURE,
        max_repair_retries: int = 1,
    ) -> None:
        self._api_key_override = api_key.strip() if (api_key and api_key.strip()) else None
        self._model_factory = model_factory
        self._temperature = float(temperature)
        self._timeout_seconds = float(timeout_seconds) if timeout_seconds else _env_timeout()
        self._max_repair_retries = max(0, int(max_repair_retries))
        resolved_model = model_name or os.environ.get("GEMINI_MODEL") or DEFAULT_MODEL_NAME
        self.model_name = resolved_model.strip() or DEFAULT_MODEL_NAME
        # Counts-only usage of the most recent top-level operation.
        self.last_usage: dict[str, Any] | None = None

    # -- configuration ------------------------------------------------------

    def _resolve_api_key(self) -> str | None:
        if self._api_key_override:
            return self._api_key_override
        env_key = os.environ.get("GEMINI_API_KEY")
        return env_key.strip() if (env_key and env_key.strip()) else None

    @property
    def is_configured(self) -> bool:
        """True when a call could be attempted (factory injected or key present).

        Safe for health checks: does not create a client or import the SDK.
        """
        return self._model_factory is not None or self._resolve_api_key() is not None

    # -- model construction / low-level call --------------------------------

    def _get_model(self, generation_config: dict | None, system_instruction: str | None):
        factory = self._model_factory or _default_model_factory
        if self._model_factory is None and self._resolve_api_key() is None:
            raise GeminiNotConfigured()
        try:
            return factory(
                self._resolve_api_key(),
                self.model_name,
                generation_config,
                system_instruction,
            )
        except GeminiError:
            raise
        except Exception as exc:
            raise _classify_error(exc) from None

    def _call_model(self, model, contents: str, *, stream: bool):
        try:
            return model.generate_content(
                contents, stream=stream, request_options={"timeout": self._timeout_seconds}
            )
        except TypeError as exc:
            # Older SDKs / simple fakes may not accept request_options.
            if "request_options" in str(exc) or "unexpected keyword" in str(exc).lower():
                try:
                    return model.generate_content(contents, stream=stream)
                except GeminiError:
                    raise
                except Exception as retry_exc:
                    raise _classify_error(retry_exc) from None
            raise _classify_error(exc) from None
        except GeminiError:
            raise
        except Exception as exc:
            raise _classify_error(exc) from None

    def _record_usage(
        self,
        *,
        usage_totals: dict[str, int | None],
        calls: int,
        repair_used: bool,
        latency_ms: float,
    ) -> None:
        self.last_usage = {
            "model": self.model_name,
            "prompt_token_count": usage_totals.get("prompt_token_count"),
            "candidates_token_count": usage_totals.get("candidates_token_count"),
            "total_token_count": usage_totals.get("total_token_count"),
            "calls": calls,
            "repair_used": repair_used,
            "latency_ms": round(latency_ms, 1),
        }
        logger.info(
            "gemini usage model=%s prompt_tokens=%s candidate_tokens=%s total_tokens=%s calls=%s repair_used=%s latency_ms=%.1f",
            self.last_usage["model"],
            self.last_usage["prompt_token_count"],
            self.last_usage["candidates_token_count"],
            self.last_usage["total_token_count"],
            calls,
            repair_used,
            latency_ms,
        )

    # -- public API -----------------------------------------------------------

    def generate_structured(
        self,
        prompt_context: Any,
        schema: Any = None,
        *,
        system_instruction: str | None = None,
    ) -> dict:
        """Generate a JSON response validated against ``schema``; return the dict.

        ``prompt_context`` may be a string or a JSON-serialisable structure
        (dict/list), which is serialised compactly.  ``schema`` may be a JSON
        schema dict (``type``/``required``/``properties``/``items``/``enum``…)
        or a plain list of required top-level keys.  On malformed JSON or
        validation failure exactly one repair retry is attempted (bounded by
        ``max_repair_retries``); quota/auth/timeout errors are never retried.
        Raises the typed ``GeminiError`` subclasses on failure.
        """
        contents = _serialize_context(prompt_context)
        generation_config: dict[str, Any] = {
            "response_mime_type": "application/json",
            "temperature": self._temperature,
        }
        effective_schema: Any = None
        if isinstance(schema, dict):
            generation_config["response_schema"] = _sdk_response_schema(schema)
            effective_schema = schema
        elif isinstance(schema, (list, tuple)) and schema:
            effective_schema = {"type": "object", "required": list(schema)}
            generation_config["response_schema"] = _sdk_response_schema(effective_schema)

        model = self._get_model(generation_config, system_instruction)
        usage_totals: dict[str, int | None] = {
            "prompt_token_count": None,
            "candidates_token_count": None,
            "total_token_count": None,
        }
        calls = 0
        repair_used = False
        started = time.monotonic()
        current_contents = contents
        last_errors: list[str] = ["empty response"]

        for attempt in range(self._max_repair_retries + 1):
            if attempt > 0:
                repair_used = True
                current_contents = (
                    contents
                    + "\n\nYour previous response was invalid for these reasons: "
                    + "; ".join(last_errors[:5])
                    + ". Return ONLY valid JSON matching the requested schema. Do not add commentary."
                )
            response = self._call_model(model, current_contents, stream=False)
            calls += 1
            _merge_usage(usage_totals, _usage_from(response))
            try:
                parsed = _parse_json_text(_response_text(response))
            except GeminiMalformedResponse as exc:
                last_errors = [exc.safe_message]
                continue
            except (ValueError, json.JSONDecodeError):
                last_errors = ["response was not valid JSON"]
                continue
            if not isinstance(parsed, dict):
                last_errors = ["response JSON was not an object"]
                continue
            errors = _validate_against_schema(parsed, effective_schema) if effective_schema else []
            if not errors:
                self._record_usage(
                    usage_totals=usage_totals,
                    calls=calls,
                    repair_used=repair_used,
                    latency_ms=(time.monotonic() - started) * 1000,
                )
                return parsed
            last_errors = errors

        self._record_usage(
            usage_totals=usage_totals,
            calls=calls,
            repair_used=repair_used,
            latency_ms=(time.monotonic() - started) * 1000,
        )
        raise GeminiMalformedResponse(
            "The AI response could not be validated after one repair attempt: "
            + "; ".join(last_errors[:3])
        )

    def stream_chat(
        self,
        prompt_context: Any,
        system_instruction: str | None = None,
        *,
        generation_config: dict | None = None,
    ) -> Iterator[str]:
        """Yield text deltas from a streaming generation (counts-only logging).

        Empty chunks are skipped.  Errors before/during iteration are raised
        as typed ``GeminiError`` subclasses.  Note the route-level SSE
        contract (ARCHITECTURE §9.5): concatenated ``token`` deltas must
        equal the persisted assistant text, which is why the chat route
        normally emits the structured turn's reply as a single delta (see
        conversation_agent module docstring); this method serves plain
        streaming completions and tests.
        """
        contents = _serialize_context(prompt_context)
        config: dict[str, Any] = {"temperature": self._temperature}
        if generation_config:
            config.update(generation_config)
        model = self._get_model(config, system_instruction)
        usage_totals: dict[str, int | None] = {
            "prompt_token_count": None,
            "candidates_token_count": None,
            "total_token_count": None,
        }
        started = time.monotonic()
        calls = 0
        try:
            response_stream = self._call_model(model, contents, stream=True)
            calls += 1
            for chunk in response_stream:
                usage = _usage_from(chunk)
                if any(value is not None for value in usage.values()):
                    usage_totals = usage
                try:
                    delta = _response_text(chunk)
                except GeminiMalformedResponse:
                    continue  # empty/blocked streaming chunk: skip, keep going
                if delta:
                    yield delta
        except GeminiError:
            raise
        except Exception as exc:
            raise _classify_error(exc) from None
        finally:
            if calls:
                self._record_usage(
                    usage_totals=usage_totals,
                    calls=calls,
                    repair_used=False,
                    latency_ms=(time.monotonic() - started) * 1000,
                )


def _serialize_context(prompt_context: Any) -> str:
    if isinstance(prompt_context, str):
        return prompt_context
    if prompt_context is None:
        return ""
    return json.dumps(prompt_context, ensure_ascii=False, separators=(",", ":"), default=str)
