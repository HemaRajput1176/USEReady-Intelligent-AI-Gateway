"""Extensible, provider-independent interfaces for local and free-tier LLM providers."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import StrEnum


class ProviderType(StrEnum):
    """Execution locality for an upstream LLM provider."""

    LOCAL = "local"
    HOSTED = "hosted"


class ProviderConfigStatus(StrEnum):
    """Configuration readiness state of a provider adapter."""

    CONFIGURED = "configured"
    UNCONFIGURED = "unconfigured"
    DISABLED = "disabled"
    BLOCKED_BY_POLICY = "blocked_by_policy"


@dataclass(frozen=True)
class ProviderMetadata:
    """Static and configuration metadata describing an LLM provider."""

    name: str
    display_name: str
    provider_type: ProviderType
    base_url: str | None = None
    model_identifiers: tuple[str, ...] = field(default_factory=tuple)
    requires_auth: bool = False
    free_tier_eligible: bool = True
    requires_billing: bool = False
    supports_streaming: bool = True


@dataclass(frozen=True)
class ProviderConfigSummary:
    """Safe, credential-free configuration snapshot for inspection and diagnostics."""

    metadata: ProviderMetadata
    config_status: ProviderConfigStatus
    health_check_supported: bool
    detail: str


@dataclass(frozen=True)
class DiscoveredModel:
    """Metadata for a locally or remotely discovered model (None when not officially reported)."""

    model_id: str
    provider: str
    available: bool
    size_bytes: int | None = None
    display_name: str | None = None
    context_window: int | None = None
    max_output_tokens: int | None = None
    supports_streaming: bool | None = None
    supports_tools: bool | None = None
    input_modalities: tuple[str, ...] | None = None
    output_modalities: tuple[str, ...] | None = None
    source: str = "api_catalog"


class BaseLLMProvider(ABC):
    """Contract that concrete Phase 2+ provider adapters must implement."""

    metadata: ProviderMetadata

    @abstractmethod
    async def health_check(self) -> bool:
        """Verify upstream provider reachability without exposing credentials."""

    @abstractmethod
    async def discover_models(self) -> list[DiscoveredModel]:
        """Return available models discovered from the provider, or empty if unavailable."""

    @abstractmethod
    async def is_model_available(self, model_id: str) -> bool:
        """Check whether a specific model identifier is ready for execution."""
