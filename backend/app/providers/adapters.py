"""Extensible adapter validation and OpenAI-compatible free-tier catalog adapter."""

from dataclasses import dataclass
from enum import StrEnum
import re
from urllib.parse import urlparse

import httpx

from app.core.security import validate_outbound_url
from app.providers.base import (
    BaseLLMProvider,
    DiscoveredModel,
    ProviderMetadata,
    ProviderType,
)
from app.providers.ollama import DiscoveryFetchError

_MODEL_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:/\-]{1,160}$")


class AdapterType(StrEnum):
    """Verified adapter implementations allowed by the gateway."""

    OLLAMA = "ollama"
    OPENAI_COMPATIBLE = "openai_compatible"
    GEMINI_FREE = "gemini_free"
    HUGGINGFACE_FREE = "huggingface_free"


class ProtocolType(StrEnum):
    """Supported upstream wire protocols."""

    OLLAMA_REST = "ollama_rest"
    OPENAI_CHAT = "openai_chat"
    GEMINI_REST = "gemini_rest"
    HF_INFERENCE = "hf_inference"


ALLOWED_PROTOCOLS_BY_ADAPTER: dict[AdapterType, set[ProtocolType]] = {
    AdapterType.OLLAMA: {ProtocolType.OLLAMA_REST},
    AdapterType.OPENAI_COMPATIBLE: {ProtocolType.OPENAI_CHAT},
    AdapterType.GEMINI_FREE: {ProtocolType.GEMINI_REST},
    AdapterType.HUGGINGFACE_FREE: {ProtocolType.HF_INFERENCE},
}


@dataclass(frozen=True)
class AdapterValidationResult:
    """Result of pre-activation adapter configuration validation."""

    valid: bool
    errors: tuple[str, ...] = ()


class AdapterValidator:
    """Validates adapter type, protocol, endpoint URL, and budget rules before activation.

    Prevents execution of unknown or unverified provider adapters.
    """

    @staticmethod
    def validate(
        *,
        adapter_type: str,
        protocol: str,
        base_url: str | None,
        auth_required: bool,
        has_credential: bool,
        requires_billing: bool,
        zero_paid_api_policy: bool,
    ) -> AdapterValidationResult:
        errors: list[str] = []

        try:
            resolved_adapter = AdapterType(adapter_type)
        except ValueError:
            errors.append(f"Unsupported or unverified adapter_type: {adapter_type!r}")
            return AdapterValidationResult(valid=False, errors=tuple(errors))

        try:
            resolved_protocol = ProtocolType(protocol)
        except ValueError:
            errors.append(f"Unsupported protocol: {protocol!r}")
            resolved_protocol = None  # type: ignore[assignment]

        if (
            resolved_protocol is not None
            and resolved_protocol not in ALLOWED_PROTOCOLS_BY_ADAPTER[resolved_adapter]
        ):
            errors.append(
                f"Protocol {protocol!r} is incompatible with adapter {adapter_type!r}."
            )

        if not base_url:
            errors.append("base_url is required for adapter activation.")
        else:
            ok, reason = validate_outbound_url(
                base_url,
                allow_local=(resolved_adapter == AdapterType.OLLAMA),
                resolve_dns=False,
            )
            if not ok and reason:
                errors.append(reason)

        if auth_required and not has_credential:
            errors.append("Authentication credential is required but not configured.")

        if zero_paid_api_policy and requires_billing:
            errors.append("Billing-required providers are blocked under zero-paid-API policy.")

        return AdapterValidationResult(valid=len(errors) == 0, errors=tuple(errors))


class OpenAICompatibleFreeAdapter(BaseLLMProvider):
    """Catalog and health adapter for OpenAI-compatible free-tier endpoints (e.g., Groq)."""

    def __init__(
        self,
        *,
        name: str,
        display_name: str,
        base_url: str,
        api_key: str | None = None,
        allowed_models: tuple[str, ...] = (),
        timeout_seconds: float = 5.0,
        max_retries: int = 1,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._allowed_models = allowed_models
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.metadata = ProviderMetadata(
            name=name,
            display_name=display_name,
            provider_type=ProviderType.HOSTED,
            base_url=self.base_url,
            model_identifiers=allowed_models,
            requires_auth=True,
            free_tier_eligible=True,
            requires_billing=False,
            supports_streaming=True,
        )

    def _headers(self) -> dict[str, str]:
        if not self._api_key:
            return {}
        return {"Authorization": f"Bearer {self._api_key}"}

    def _is_trusted_endpoint(self) -> bool:
        ok, _ = validate_outbound_url(self.base_url, allow_local=False, resolve_dns=True)
        return ok

    async def health_check(self) -> bool:
        """Verify endpoint reachability via /models without exposing credentials."""
        if not self._api_key or not self._is_trusted_endpoint():
            return False
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds, follow_redirects=False
            ) as client:
                resp = await client.get(f"{self.base_url}/models", headers=self._headers())
                if 300 <= resp.status_code < 400:
                    return False
                return resp.status_code == 200
        except httpx.RequestError:
            return False

    async def discover_catalog(self) -> list[DiscoveredModel]:
        """Fetch official OpenAI-compatible /models catalog with validation and retry."""
        if not self._is_trusted_endpoint():
            raise DiscoveryFetchError(
                "Refusing to send credentials to untrusted or SSRF-restricted endpoint."
            )
        if not self._api_key:
            raise DiscoveryFetchError(
                f"Credentials not configured for provider '{self.metadata.name}'."
            )

        last_exc: Exception | None = None
        payload: object = None

        for attempt in range(self.max_retries + 1):
            try:
                async with httpx.AsyncClient(
                    timeout=self.timeout_seconds, follow_redirects=False
                ) as client:
                    resp = await client.get(
                        f"{self.base_url}/models", headers=self._headers()
                    )
                    if 300 <= resp.status_code < 400:
                        raise DiscoveryFetchError(
                            f"Refusing unsafe HTTP redirect during catalog discovery for '{self.metadata.name}'."
                        )
                    resp.raise_for_status()
                    payload = resp.json()
                last_exc = None
                break
            except httpx.TimeoutException as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    continue
            except (httpx.RequestError, httpx.HTTPStatusError, ValueError) as exc:
                raise DiscoveryFetchError(
                    f"Catalog discovery failed for '{self.metadata.name}' ({type(exc).__name__})."
                ) from exc

        if last_exc is not None:
            raise DiscoveryFetchError(
                f"Catalog discovery timed out for '{self.metadata.name}' ({type(last_exc).__name__})."
            ) from last_exc

        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            raise DiscoveryFetchError(
                "Invalid OpenAI-compatible /models response: expected object with 'data' list."
            )

        seen: set[str] = set()
        models: list[DiscoveredModel] = []
        for item in payload["data"]:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                continue
            model_id = item["id"].strip()
            if not _MODEL_ID_PATTERN.match(model_id) or model_id in seen:
                continue
            seen.add(model_id)

            raw_ctx = item.get("context_window")
            raw_max_out = item.get("max_completion_tokens") or item.get("max_output_tokens")
            active_flag = item.get("active")
            is_avail = bool(active_flag) if isinstance(active_flag, bool) else True
            if self._allowed_models and model_id not in self._allowed_models:
                is_avail = False

            models.append(
                DiscoveredModel(
                    model_id=model_id,
                    provider=self.metadata.name,
                    available=is_avail,
                    display_name=str(item["name"]) if isinstance(item.get("name"), str) else model_id,
                    context_window=int(raw_ctx) if isinstance(raw_ctx, int) and raw_ctx > 0 else None,
                    max_output_tokens=(
                        int(raw_max_out)
                        if isinstance(raw_max_out, int) and raw_max_out > 0
                        else None
                    ),
                    supports_streaming=True if is_avail else None,
                    source=(
                        "api_catalog"
                        if is_avail
                        else "api_catalog_unverified_free"
                    ),
                )
            )
        return models

    async def discover_models(self) -> list[DiscoveredModel]:
        """Fetch official OpenAI-compatible /models catalog, returning [] on failure."""
        try:
            return await self.discover_catalog()
        except DiscoveryFetchError:
            return []

    async def is_model_available(self, model_id: str) -> bool:
        models = await self.discover_models()
        return any(m.model_id == model_id for m in models)
