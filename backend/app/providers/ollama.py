"""Ollama local LLM provider foundation (never assumes local daemon or GPU)."""

from dataclasses import dataclass
import re

import httpx

from app.core.security import validate_outbound_url
from app.providers.base import (
    BaseLLMProvider,
    DiscoveredModel,
    ProviderMetadata,
    ProviderType,
)

_MODEL_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:/\-]{1,160}$")


class DiscoveryFetchError(RuntimeError):
    """Raised when catalog discovery fails due to timeout, HTTP error, or invalid payload."""


@dataclass(frozen=True)
class OllamaHealthResult:
    """Structured result of an explicit local Ollama health check."""

    reachable: bool
    base_url: str
    discovered_model_count: int = 0
    error: str | None = None


class OllamaProvider(BaseLLMProvider):
    """Foundation adapter for local model discovery and health checks via Ollama.

    Does not assume Ollama is installed or running, does not assume GPU availability,
    and never downloads models automatically.
    """

    def __init__(
        self,
        base_url: str = "http://localhost:11434",
        timeout_seconds: float = 5.0,
        configured_models: tuple[str, ...] = (),
        max_retries: int = 1,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.metadata = ProviderMetadata(
            name="ollama",
            display_name="Ollama (Local)",
            provider_type=ProviderType.LOCAL,
            base_url=self.base_url,
            model_identifiers=configured_models,
            requires_auth=False,
            free_tier_eligible=True,
            requires_billing=False,
            supports_streaming=True,
        )

    async def health_check(self) -> bool:
        """Probe Ollama local /api/tags endpoint with strict timeout handling."""
        result = await self.check_health_detail()
        return result.reachable

    async def check_health_detail(self) -> OllamaHealthResult:
        """Return structured reachability details without raising on connection refusal."""
        ok, _ = validate_outbound_url(self.base_url, allow_local=True, resolve_dns=False)
        if not ok:
            return OllamaHealthResult(
                reachable=False,
                base_url=self.base_url,
                error="BlockedBySSRFPolicy",
            )
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds, follow_redirects=False
            ) as client:
                response = await client.get(f"{self.base_url}/api/tags")
                if 300 <= response.status_code < 400:
                    return OllamaHealthResult(
                        reachable=False,
                        base_url=self.base_url,
                        error="UnsafeRedirectBlocked",
                    )
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict) or not isinstance(
                    payload.get("models", []), list
                ):
                    return OllamaHealthResult(
                        reachable=False,
                        base_url=self.base_url,
                        error="InvalidCatalogPayload",
                    )
                models = payload.get("models", [])
                return OllamaHealthResult(
                    reachable=True,
                    base_url=self.base_url,
                    discovered_model_count=len(models),
                )
        except (httpx.RequestError, httpx.HTTPStatusError, ValueError) as exc:
            return OllamaHealthResult(
                reachable=False,
                base_url=self.base_url,
                error=type(exc).__name__,
            )

    async def discover_catalog(self) -> list[DiscoveredModel]:
        """Fetch and validate local Ollama /api/tags catalog with bounded retry on timeout."""
        ok, reason = validate_outbound_url(
            self.base_url, allow_local=True, resolve_dns=False
        )
        if not ok:
            raise DiscoveryFetchError(
                reason or "Ollama base_url blocked by SSRF policy."
            )
        last_exc: Exception | None = None
        payload: object = None

        for attempt in range(self.max_retries + 1):
            try:
                async with httpx.AsyncClient(
                    timeout=self.timeout_seconds, follow_redirects=False
                ) as client:
                    response = await client.get(f"{self.base_url}/api/tags")
                    if 300 <= response.status_code < 400:
                        raise DiscoveryFetchError(
                            "Refusing unsafe HTTP redirect from Ollama endpoint."
                        )
                    response.raise_for_status()
                    payload = response.json()
                last_exc = None
                break
            except httpx.TimeoutException as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    continue
            except (httpx.RequestError, httpx.HTTPStatusError, ValueError) as exc:
                raise DiscoveryFetchError(
                    f"Ollama catalog discovery failed ({type(exc).__name__})."
                ) from exc

        if last_exc is not None:
            raise DiscoveryFetchError(
                f"Ollama catalog discovery timed out ({type(last_exc).__name__})."
            ) from last_exc

        if not isinstance(payload, dict) or not isinstance(payload.get("models"), list):
            raise DiscoveryFetchError(
                "Invalid Ollama /api/tags response: expected JSON object with 'models' list."
            )

        seen: set[str] = set()
        discovered: list[DiscoveredModel] = []
        for entry in payload["models"]:
            if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
                continue
            model_id = entry["name"].strip()
            if not _MODEL_ID_PATTERN.match(model_id) or model_id in seen:
                continue
            seen.add(model_id)
            size_val = entry.get("size")
            discovered.append(
                DiscoveredModel(
                    model_id=model_id,
                    provider=self.metadata.name,
                    available=True,
                    size_bytes=int(size_val) if isinstance(size_val, int) else None,
                    display_name=model_id,
                    source="ollama_local",
                )
            )
        return discovered

    async def discover_models(self) -> list[DiscoveredModel]:
        """Discover locally pulled Ollama models, returning [] on failure."""
        try:
            return await self.discover_catalog()
        except DiscoveryFetchError:
            return []

    async def is_model_available(self, model_id: str) -> bool:
        """Return True only if model_id is already present in local Ollama tags."""
        models = await self.discover_models()
        return any(m.model_id == model_id for m in models)
