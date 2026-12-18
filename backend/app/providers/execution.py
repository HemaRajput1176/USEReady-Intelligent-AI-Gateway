"""Provider-independent execution and streaming interface with error mapping."""

from abc import ABC, abstractmethod
import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
import json
import math
import re
import time
from urllib.parse import urlparse

import httpx

from app.core.exceptions import (
    BudgetRestrictionError,
    ModelUnavailableError,
    ProviderConfigurationError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    QuotaExhaustedError,
    RateLimitExhaustedError,
    UnsupportedFeatureError,
)
from app.core.security import validate_outbound_url

_DURATION_PART_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(ms|h|m|s)", re.IGNORECASE)


@dataclass(frozen=True)
class UpstreamRateLimitHeaders:
    """Normalized upstream provider rate-limit headers (e.g., Groq x-ratelimit-*)."""

    limit_requests: int | None = None
    remaining_requests: int | None = None
    reset_requests_seconds: float | None = None
    limit_tokens: int | None = None
    remaining_tokens: int | None = None
    reset_tokens_seconds: float | None = None
    retry_after_seconds: int | None = None


def parse_reset_duration_seconds(raw: str | None) -> float | None:
    """Parse duration strings such as '2m59.56s', '7.66s', or numeric seconds."""
    if not raw:
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        val = float(text)
        return val if val >= 0 else None
    except ValueError:
        pass

    matches = _DURATION_PART_RE.findall(text)
    if not matches:
        return None
    total = 0.0
    for num_str, unit in matches:
        val = float(num_str)
        u = unit.lower()
        if u == "h":
            total += val * 3600.0
        elif u == "m":
            total += val * 60.0
        elif u == "s":
            total += val
        elif u == "ms":
            total += val / 1000.0
    return round(total, 3)


def _parse_optional_int(raw: str | None) -> int | None:
    if raw is None:
        return None
    try:
        return int(raw.strip())
    except ValueError:
        return None


def parse_rate_limit_headers(headers: httpx.Headers | dict[str, str]) -> UpstreamRateLimitHeaders | None:
    """Extract standard upstream rate-limit and Retry-After headers safely."""
    lowered = {k.lower(): v for k, v in headers.items()}
    limit_req = _parse_optional_int(lowered.get("x-ratelimit-limit-requests"))
    rem_req = _parse_optional_int(lowered.get("x-ratelimit-remaining-requests"))
    reset_req = parse_reset_duration_seconds(lowered.get("x-ratelimit-reset-requests"))
    limit_tok = _parse_optional_int(lowered.get("x-ratelimit-limit-tokens"))
    rem_tok = _parse_optional_int(lowered.get("x-ratelimit-remaining-tokens"))
    reset_tok = parse_reset_duration_seconds(lowered.get("x-ratelimit-reset-tokens"))
    retry_after = _parse_optional_int(lowered.get("retry-after"))

    if all(
        v is None
        for v in (limit_req, rem_req, reset_req, limit_tok, rem_tok, reset_tok, retry_after)
    ):
        return None
    return UpstreamRateLimitHeaders(
        limit_requests=limit_req,
        remaining_requests=rem_req,
        reset_requests_seconds=reset_req,
        limit_tokens=limit_tok,
        remaining_tokens=rem_tok,
        reset_tokens_seconds=reset_tok,
        retry_after_seconds=retry_after,
    )


@dataclass(frozen=True)
class ProviderMessageInput:
    """Normalized message payload passed to execution adapters."""

    role: str
    content: str


@dataclass(frozen=True)
class ProviderExecutionRequest:
    """Normalized execution request independent of upstream provider protocol."""

    provider_slug: str
    model_id: str
    messages: tuple[ProviderMessageInput, ...]
    temperature: float
    max_tokens: int | None
    timeout_seconds: float
    request_id: str


@dataclass(frozen=True)
class NormalizedCompletionResult:
    """Normalized response returned by any provider execution adapter.

    Usage fields remain None and usage_reported=False when an upstream provider
    does not report token usage, distinguishing missing metadata from genuine zero.
    """

    provider: str
    model: str
    content: str
    finish_reason: str
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    latency_ms: float
    usage_reported: bool = False
    actual_cost_usd: float | None = None
    provider_request_id: str | None = None
    rate_limits: UpstreamRateLimitHeaders | None = None


@dataclass(frozen=True)
class StreamChunk:
    """Incremental provider chunk emitted during genuine streaming inference."""

    content: str
    finish_reason: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    usage_reported: bool = False
    provider_request_id: str | None = None
    actual_cost_usd: float | None = None
    rate_limits: UpstreamRateLimitHeaders | None = None


class BaseExecutionAdapter(ABC):
    """Execution contract for verified free-tier or local LLM adapters."""

    provider_slug: str
    supports_streaming: bool = True

    @abstractmethod
    async def execute_chat(
        self, request: ProviderExecutionRequest
    ) -> NormalizedCompletionResult:
        """Execute a non-streaming chat completion against the upstream provider."""

    async def stream_chat(
        self, request: ProviderExecutionRequest
    ) -> AsyncIterator[StreamChunk]:
        """Stream real incremental chunks from the upstream provider."""
        raise UnsupportedFeatureError(
            f"Provider '{self.provider_slug}' does not support streaming responses."
        )
        if False:  # pragma: no cover
            yield StreamChunk(content="")


def _is_trusted_https_or_local(base_url: str, *, allow_local: bool = False) -> bool:
    ok, _ = validate_outbound_url(base_url, allow_local=allow_local, resolve_dns=True)
    return ok


def _guard_no_redirect(provider_slug: str, response: httpx.Response) -> None:
    if 300 <= response.status_code < 400:
        raise ProviderConfigurationError(
            f"Refusing unsafe HTTP redirect (HTTP {response.status_code}) from provider '{provider_slug}'.",
            upstream_status_code=response.status_code,
        )


def _map_http_status_error(
    provider_slug: str, exc: httpx.HTTPStatusError
) -> Exception:
    status_code = exc.response.status_code
    if status_code == 404:
        return ModelUnavailableError(
            f"Requested model was not found on provider '{provider_slug}' (HTTP 404).",
            upstream_status_code=404,
        )
    if status_code == 429:
        rl = parse_rate_limit_headers(exc.response.headers)
        retry_after: int | None = rl.retry_after_seconds if rl else None
        if retry_after is None and rl is not None:
            reset_val = rl.reset_requests_seconds or rl.reset_tokens_seconds
            if reset_val is not None and reset_val > 0:
                retry_after = max(1, math.ceil(reset_val))
        if rl is not None and rl.remaining_requests == 0:
            return QuotaExhaustedError(
                f"Provider '{provider_slug}' daily request quota exhausted (HTTP 429).",
                upstream_status_code=429,
                retry_after_seconds=retry_after,
            )
        return RateLimitExhaustedError(
            f"Provider '{provider_slug}' returned HTTP 429 rate limit.",
            upstream_status_code=429,
            retry_after_seconds=retry_after,
        )
    if status_code in (401, 403):
        return ProviderConfigurationError(
            f"Provider '{provider_slug}' rejected configured credentials (HTTP {status_code}).",
            upstream_status_code=status_code,
        )
    return ProviderUnavailableError(
        f"Provider '{provider_slug}' returned upstream HTTP {status_code}.",
        upstream_status_code=status_code,
    )


class OllamaExecutionAdapter(BaseExecutionAdapter):
    """Local Ollama /api/chat execution and NDJSON streaming adapter."""

    def __init__(self, base_url: str, timeout_seconds: float = 30.0) -> None:
        self.provider_slug = "ollama"
        self.supports_streaming = True
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds

    def _build_payload(
        self, request: ProviderExecutionRequest, *, stream: bool
    ) -> dict[str, object]:
        options: dict[str, object] = {"temperature": request.temperature}
        if request.max_tokens is not None:
            options["num_predict"] = request.max_tokens
        return {
            "model": request.model_id,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "stream": stream,
            "options": options,
        }

    async def execute_chat(
        self, request: ProviderExecutionRequest
    ) -> NormalizedCompletionResult:
        ok, reason = validate_outbound_url(
            self.base_url, allow_local=True, resolve_dns=False
        )
        if not ok:
            raise ProviderConfigurationError(
                reason or "Ollama base_url blocked by SSRF policy."
            )
        start = time.perf_counter()
        payload = self._build_payload(request, stream=False)

        async with httpx.AsyncClient(
            timeout=request.timeout_seconds, follow_redirects=False
        ) as client:
            resp = await client.post(f"{self.base_url}/api/chat", json=payload)
            _guard_no_redirect(self.provider_slug, resp)
            resp.raise_for_status()
            data = resp.json()

        message = data.get("message", {}) if isinstance(data, dict) else {}
        content = str(message.get("content", ""))

        raw_prompt = data.get("prompt_eval_count") if isinstance(data, dict) else None
        raw_completion = data.get("eval_count") if isinstance(data, dict) else None
        usage_reported = isinstance(raw_prompt, int) or isinstance(raw_completion, int)
        prompt_tokens = int(raw_prompt) if isinstance(raw_prompt, int) else None
        completion_tokens = int(raw_completion) if isinstance(raw_completion, int) else None
        total_tokens = (
            (prompt_tokens or 0) + (completion_tokens or 0)
            if usage_reported
            else None
        )
        latency_ms = round((time.perf_counter() - start) * 1000, 2)

        return NormalizedCompletionResult(
            provider=self.provider_slug,
            model=request.model_id,
            content=content,
            finish_reason=str(data.get("done_reason") or "stop"),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            latency_ms=latency_ms,
            usage_reported=usage_reported,
            actual_cost_usd=0.0,
            provider_request_id=resp.headers.get("x-request-id"),
        )

    async def stream_chat(
        self, request: ProviderExecutionRequest
    ) -> AsyncIterator[StreamChunk]:
        ok, reason = validate_outbound_url(
            self.base_url, allow_local=True, resolve_dns=False
        )
        if not ok:
            raise ProviderConfigurationError(
                reason or "Ollama base_url blocked by SSRF policy."
            )
        payload = self._build_payload(request, stream=True)
        async with httpx.AsyncClient(
            timeout=request.timeout_seconds, follow_redirects=False
        ) as client:
            async with client.stream(
                "POST", f"{self.base_url}/api/chat", json=payload
            ) as resp:
                _guard_no_redirect(self.provider_slug, resp)
                resp.raise_for_status()
                req_hdr = resp.headers.get("x-request-id")
                async for line in resp.aiter_lines():
                    if not line.strip():
                        continue
                    chunk_data = json.loads(line)
                    if not isinstance(chunk_data, dict):
                        continue
                    msg = chunk_data.get("message") or {}
                    text = str(msg.get("content", "")) if isinstance(msg, dict) else ""
                    done = bool(chunk_data.get("done", False))

                    if done:
                        raw_prompt = chunk_data.get("prompt_eval_count")
                        raw_completion = chunk_data.get("eval_count")
                        usage_reported = isinstance(raw_prompt, int) or isinstance(
                            raw_completion, int
                        )
                        p_tok = int(raw_prompt) if isinstance(raw_prompt, int) else None
                        c_tok = int(raw_completion) if isinstance(raw_completion, int) else None
                        tot = (p_tok or 0) + (c_tok or 0) if usage_reported else None
                        yield StreamChunk(
                            content=text,
                            finish_reason=str(chunk_data.get("done_reason") or "stop"),
                            prompt_tokens=p_tok,
                            completion_tokens=c_tok,
                            total_tokens=tot,
                            usage_reported=usage_reported,
                            provider_request_id=req_hdr,
                            actual_cost_usd=0.0,
                        )
                        break

                    if text:
                        yield StreamChunk(
                            content=text,
                            provider_request_id=req_hdr,
                            actual_cost_usd=0.0,
                        )


class GeminiFreeExecutionAdapter(BaseExecutionAdapter):
    """Google Gemini API free-tier execution & SSE streaming adapter."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None,
        allowed_free_models: tuple[str, ...] = (),
        timeout_seconds: float = 30.0,
    ) -> None:
        self.provider_slug = "gemini"
        self.supports_streaming = True
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._allowed_free_models = allowed_free_models
        self.timeout_seconds = timeout_seconds

    def _validate_preconditions(self, model_id: str) -> None:
        if not self._api_key:
            raise ProviderConfigurationError(
                "GEMINI_API_KEY is not configured for Gemini free-tier execution."
            )
        if not _is_trusted_https_or_local(self.base_url):
            raise ProviderConfigurationError(
                "Refusing to send Gemini credentials over an untrusted non-HTTPS endpoint."
            )
        if self._allowed_free_models and model_id not in self._allowed_free_models:
            raise BudgetRestrictionError(
                f"Model '{model_id}' is not in the verified Gemini free-tier allowlist."
            )

    @staticmethod
    def _build_payload(request: ProviderExecutionRequest) -> dict[str, object]:
        system_parts: list[dict[str, str]] = []
        contents: list[dict[str, object]] = []

        for msg in request.messages:
            if msg.role == "system":
                system_parts.append({"text": msg.content})
            elif msg.role == "assistant":
                contents.append({"role": "model", "parts": [{"text": msg.content}]})
            elif msg.role == "user":
                contents.append({"role": "user", "parts": [{"text": msg.content}]})
            else:
                raise UnsupportedFeatureError(
                    f"Message role '{msg.role}' is not supported by Gemini adapter."
                )

        if not contents:
            raise UnsupportedFeatureError(
                "At least one non-system user or assistant message is required for Gemini."
            )

        gen_config: dict[str, object] = {"temperature": request.temperature}
        if request.max_tokens is not None:
            gen_config["maxOutputTokens"] = request.max_tokens

        payload: dict[str, object] = {
            "contents": contents,
            "generationConfig": gen_config,
        }
        if system_parts:
            payload["systemInstruction"] = {"parts": system_parts}
        return payload

    @staticmethod
    def _extract_text_and_finish(data: dict[str, object]) -> tuple[str, str | None]:
        candidates = data.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            return "", None
        first = candidates[0] if isinstance(candidates[0], dict) else {}
        content_obj = first.get("content") if isinstance(first, dict) else {}
        parts = content_obj.get("parts") if isinstance(content_obj, dict) else []
        texts: list[str] = []
        if isinstance(parts, list):
            for part in parts:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    texts.append(part["text"])
        raw_finish = first.get("finishReason") if isinstance(first, dict) else None
        finish = str(raw_finish).lower() if isinstance(raw_finish, str) else None
        return "".join(texts), finish

    @staticmethod
    def _extract_usage(
        data: dict[str, object],
    ) -> tuple[bool, int | None, int | None, int | None]:
        usage = data.get("usageMetadata")
        if not isinstance(usage, dict):
            return False, None, None, None
        p_raw = usage.get("promptTokenCount")
        c_raw = usage.get("candidatesTokenCount")
        t_raw = usage.get("totalTokenCount")
        reported = any(isinstance(v, int) for v in (p_raw, c_raw, t_raw))
        if not reported:
            return False, None, None, None
        p_tok = int(p_raw) if isinstance(p_raw, int) else None
        c_tok = int(c_raw) if isinstance(c_raw, int) else None
        t_tok = (
            int(t_raw)
            if isinstance(t_raw, int)
            else (p_tok or 0) + (c_tok or 0)
        )
        return True, p_tok, c_tok, t_tok

    async def execute_chat(
        self, request: ProviderExecutionRequest
    ) -> NormalizedCompletionResult:
        self._validate_preconditions(request.model_id)
        start = time.perf_counter()
        payload = self._build_payload(request)
        headers = {"x-goog-api-key": self._api_key or ""}

        async with httpx.AsyncClient(
            timeout=request.timeout_seconds, follow_redirects=False
        ) as client:
            resp = await client.post(
                f"{self.base_url}/models/{request.model_id}:generateContent",
                json=payload,
                headers=headers,
            )
            _guard_no_redirect(self.provider_slug, resp)
            resp.raise_for_status()
            data = resp.json()

        if not isinstance(data, dict):
            raise ProviderUnavailableError("Malformed JSON response from Gemini API.")

        text, finish = self._extract_text_and_finish(data)
        reported, p_tok, c_tok, t_tok = self._extract_usage(data)
        provider_req_id = (
            str(data["responseId"])
            if isinstance(data.get("responseId"), str)
            else resp.headers.get("x-request-id")
        )
        latency_ms = round((time.perf_counter() - start) * 1000, 2)

        return NormalizedCompletionResult(
            provider=self.provider_slug,
            model=request.model_id,
            content=text,
            finish_reason=finish or "stop",
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            total_tokens=t_tok,
            latency_ms=latency_ms,
            usage_reported=reported,
            actual_cost_usd=0.0,
            provider_request_id=provider_req_id,
        )

    async def stream_chat(
        self, request: ProviderExecutionRequest
    ) -> AsyncIterator[StreamChunk]:
        self._validate_preconditions(request.model_id)
        payload = self._build_payload(request)
        headers = {"x-goog-api-key": self._api_key or ""}

        async with httpx.AsyncClient(
            timeout=request.timeout_seconds, follow_redirects=False
        ) as client:
            async with client.stream(
                "POST",
                f"{self.base_url}/models/{request.model_id}:streamGenerateContent",
                params={"alt": "sse"},
                json=payload,
                headers=headers,
            ) as resp:
                _guard_no_redirect(self.provider_slug, resp)
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    raw_json = line[5:].strip()
                    if not raw_json or raw_json == "[DONE]":
                        continue
                    data = json.loads(raw_json)
                    if not isinstance(data, dict):
                        continue
                    text, finish = self._extract_text_and_finish(data)
                    reported, p_tok, c_tok, t_tok = self._extract_usage(data)
                    provider_req_id = (
                        str(data["responseId"])
                        if isinstance(data.get("responseId"), str)
                        else None
                    )
                    if text or finish or reported:
                        yield StreamChunk(
                            content=text,
                            finish_reason=finish,
                            prompt_tokens=p_tok,
                            completion_tokens=c_tok,
                            total_tokens=t_tok,
                            usage_reported=reported,
                            provider_request_id=provider_req_id,
                            actual_cost_usd=0.0,
                        )


class OpenAICompatibleExecutionAdapter(BaseExecutionAdapter):
    """Execution & SSE streaming adapter for verified OpenAI-compatible free-tier APIs."""

    def __init__(
        self,
        *,
        provider_slug: str,
        base_url: str,
        api_key: str | None,
        allowed_free_models: tuple[str, ...] = (),
        verified_free_tier: bool = False,
        timeout_seconds: float = 30.0,
    ) -> None:
        self.provider_slug = provider_slug
        self.supports_streaming = True
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._allowed_free_models = allowed_free_models
        self._verified_free_tier = verified_free_tier
        self.timeout_seconds = timeout_seconds

    def _validate_preconditions(self, model_id: str) -> None:
        if not self._api_key:
            raise ProviderConfigurationError(
                f"Credentials for provider '{self.provider_slug}' are not configured."
            )
        if not _is_trusted_https_or_local(self.base_url):
            raise ProviderConfigurationError(
                f"Refusing to send credentials to untrusted endpoint for '{self.provider_slug}'."
            )
        if self._allowed_free_models and model_id not in self._allowed_free_models:
            raise BudgetRestrictionError(
                f"Model '{model_id}' is not in the verified free-tier allowlist for '{self.provider_slug}'."
            )

    @staticmethod
    def _parse_usage(
        usage: object,
    ) -> tuple[bool, int | None, int | None, int | None]:
        if not isinstance(usage, dict):
            return False, None, None, None
        if not any(
            isinstance(usage.get(k), int)
            for k in ("prompt_tokens", "completion_tokens", "total_tokens")
        ):
            return False, None, None, None
        p_tok = int(usage["prompt_tokens"]) if isinstance(usage.get("prompt_tokens"), int) else None
        c_tok = (
            int(usage["completion_tokens"])
            if isinstance(usage.get("completion_tokens"), int)
            else None
        )
        t_tok = (
            int(usage["total_tokens"])
            if isinstance(usage.get("total_tokens"), int)
            else (p_tok or 0) + (c_tok or 0)
        )
        return True, p_tok, c_tok, t_tok

    async def execute_chat(
        self, request: ProviderExecutionRequest
    ) -> NormalizedCompletionResult:
        self._validate_preconditions(request.model_id)
        start = time.perf_counter()
        payload: dict[str, object] = {
            "model": request.model_id,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "temperature": request.temperature,
            "stream": False,
        }
        if request.max_tokens is not None:
            payload["max_tokens"] = request.max_tokens

        headers = {"Authorization": f"Bearer {self._api_key}"}
        async with httpx.AsyncClient(
            timeout=request.timeout_seconds, follow_redirects=False
        ) as client:
            resp = await client.post(
                f"{self.base_url}/chat/completions", json=payload, headers=headers
            )
            _guard_no_redirect(self.provider_slug, resp)
            resp.raise_for_status()
            try:
                data = resp.json()
            except ValueError as exc:
                raise ProviderUnavailableError(
                    f"Malformed JSON response from provider '{self.provider_slug}'."
                ) from exc

        if not isinstance(data, dict) or not isinstance(data.get("choices"), list):
            raise ProviderUnavailableError(
                f"Unexpected response structure from provider '{self.provider_slug}'."
            )

        choices = data.get("choices", [])
        first = choices[0] if choices and isinstance(choices[0], dict) else {}
        msg = first.get("message", {}) if isinstance(first.get("message"), dict) else {}
        usage_reported, p_tok, c_tok, t_tok = self._parse_usage(data.get("usage"))
        provider_req_id = (
            str(data["id"])
            if isinstance(data.get("id"), str)
            else resp.headers.get("x-request-id")
        )
        rate_limits = parse_rate_limit_headers(resp.headers)
        latency_ms = round((time.perf_counter() - start) * 1000, 2)

        return NormalizedCompletionResult(
            provider=self.provider_slug,
            model=str(data.get("model") or request.model_id),
            content=str(msg.get("content") or ""),
            finish_reason=str(first.get("finish_reason") or "stop"),
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            total_tokens=t_tok,
            latency_ms=latency_ms,
            usage_reported=usage_reported,
            actual_cost_usd=0.0 if self._verified_free_tier else None,
            provider_request_id=provider_req_id,
            rate_limits=rate_limits,
        )

    async def stream_chat(
        self, request: ProviderExecutionRequest
    ) -> AsyncIterator[StreamChunk]:
        self._validate_preconditions(request.model_id)
        payload: dict[str, object] = {
            "model": request.model_id,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "temperature": request.temperature,
            "stream": True,
        }
        if request.max_tokens is not None:
            payload["max_tokens"] = request.max_tokens

        headers = {"Authorization": f"Bearer {self._api_key}"}
        async with httpx.AsyncClient(
            timeout=request.timeout_seconds, follow_redirects=False
        ) as client:
            async with client.stream(
                "POST",
                f"{self.base_url}/chat/completions",
                json=payload,
                headers=headers,
            ) as resp:
                _guard_no_redirect(self.provider_slug, resp)
                resp.raise_for_status()
                rate_limits = parse_rate_limit_headers(resp.headers)
                emitted_rate_limits = False
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    raw_json = line[5:].strip()
                    if not raw_json:
                        continue
                    if raw_json == "[DONE]":
                        break
                    try:
                        data = json.loads(raw_json)
                    except ValueError as exc:
                        raise ProviderUnavailableError(
                            f"Malformed streaming chunk from provider '{self.provider_slug}'."
                        ) from exc
                    if not isinstance(data, dict):
                        continue
                    choices = data.get("choices") or []
                    first = choices[0] if isinstance(choices, list) and choices else {}
                    delta = first.get("delta") if isinstance(first, dict) else {}
                    text = (
                        str(delta.get("content", ""))
                        if isinstance(delta, dict) and delta.get("content") is not None
                        else ""
                    )
                    finish = (
                        str(first["finish_reason"])
                        if isinstance(first, dict) and isinstance(first.get("finish_reason"), str)
                        else None
                    )
                    reported, p_tok, c_tok, t_tok = self._parse_usage(data.get("usage"))
                    req_id = str(data["id"]) if isinstance(data.get("id"), str) else None
                    if text or finish or reported:
                        rl_chunk = rate_limits if not emitted_rate_limits else None
                        emitted_rate_limits = True
                        yield StreamChunk(
                            content=text,
                            finish_reason=finish,
                            prompt_tokens=p_tok,
                            completion_tokens=c_tok,
                            total_tokens=t_tok,
                            usage_reported=reported,
                            provider_request_id=req_id,
                            actual_cost_usd=0.0 if self._verified_free_tier else None,
                            rate_limits=rl_chunk,
                        )


class ProviderExecutor:
    """Executes or streams an adapter with timeout protection, bounded transient retry, and error mapping."""

    @staticmethod
    async def execute(
        adapter: BaseExecutionAdapter,
        request: ProviderExecutionRequest,
        *,
        max_retries: int = 0,
    ) -> NormalizedCompletionResult:
        attempts = max(0, max_retries) + 1
        last_exc: Exception | None = None
        for idx in range(attempts):
            try:
                async with asyncio.timeout(request.timeout_seconds):
                    return await adapter.execute_chat(request)
            except (TimeoutError, httpx.TimeoutException) as exc:
                last_exc = ProviderTimeoutError(
                    f"Provider '{adapter.provider_slug}' timed out after {request.timeout_seconds}s."
                )
                last_exc.__cause__ = exc
            except httpx.HTTPStatusError as exc:
                mapped = _map_http_status_error(adapter.provider_slug, exc)
                # Retry only upstream 5xx server errors; never retry 401/403/404/429
                if exc.response.status_code >= 500 and idx < attempts - 1:
                    last_exc = mapped
                    continue
                raise mapped from exc
            except httpx.RequestError as exc:
                last_exc = ProviderUnavailableError(
                    f"Provider '{adapter.provider_slug}' is unreachable ({type(exc).__name__})."
                )
                last_exc.__cause__ = exc
        assert last_exc is not None
        raise last_exc

    @staticmethod
    async def stream(
        adapter: BaseExecutionAdapter,
        request: ProviderExecutionRequest,
    ) -> AsyncIterator[StreamChunk]:
        if not adapter.supports_streaming:
            raise UnsupportedFeatureError(
                f"Provider '{adapter.provider_slug}' does not support streaming."
            )
        try:
            async with asyncio.timeout(request.timeout_seconds):
                async for chunk in adapter.stream_chat(request):
                    yield chunk
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise ProviderTimeoutError(
                f"Provider '{adapter.provider_slug}' timed out while streaming."
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise _map_http_status_error(adapter.provider_slug, exc) from exc
        except httpx.RequestError as exc:
            raise ProviderUnavailableError(
                f"Provider '{adapter.provider_slug}' became unreachable ({type(exc).__name__})."
            ) from exc
