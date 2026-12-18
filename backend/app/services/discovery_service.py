"""Provider and model discovery service supporting API, Ollama, and manual catalogs."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import os

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.logging import redact_sensitive_text
from app.models.registry import DiscoveryRunRecord, ProviderRecord
from app.providers.adapters import (
    AdapterType,
    AdapterValidator,
    OpenAICompatibleFreeAdapter,
)
from app.providers.base import BaseLLMProvider, DiscoveredModel
from app.providers.ollama import DiscoveryFetchError, OllamaProvider
from app.repositories.registry_repository import RegistryRepository


@dataclass(frozen=True)
class ExistingModelSnapshot:
    """Lightweight representation of a persisted model before discovery diffing."""

    model_id: str
    is_available: bool
    is_deprecated: bool
    metadata_hash: str | None = None


@dataclass(frozen=True)
class CatalogModelSpec:
    """Normalized model specification from either API discovery or manual catalog."""

    model_id: str
    display_name: str | None = None
    capabilities: dict[str, object] = field(default_factory=dict)
    context_window: int | None = None
    max_output_tokens: int | None = None
    is_available: bool = True
    supports_streaming: bool | None = None
    supports_tools: bool | None = None
    input_modalities: tuple[str, ...] | None = None
    output_modalities: tuple[str, ...] | None = None
    source: str = "api_catalog"

    def compute_hash(self) -> str:
        raw = json.dumps(
            {
                "model_id": self.model_id,
                "display_name": self.display_name,
                "capabilities": self.capabilities,
                "context_window": self.context_window,
                "max_output_tokens": self.max_output_tokens,
                "supports_streaming": self.supports_streaming,
                "supports_tools": self.supports_tools,
                "input_modalities": self.input_modalities,
                "output_modalities": self.output_modalities,
            },
            sort_keys=True,
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def to_sync_dict(self) -> dict[str, object]:
        return {
            "model_id": self.model_id,
            "display_name": self.display_name,
            "capabilities": self.capabilities,
            "context_window": self.context_window,
            "max_output_tokens": self.max_output_tokens,
            "is_available": self.is_available,
            "supports_streaming": self.supports_streaming,
            "supports_tools": self.supports_tools,
            "input_modalities": list(self.input_modalities) if self.input_modalities else None,
            "output_modalities": list(self.output_modalities) if self.output_modalities else None,
            "source": self.source,
            "metadata_hash": self.compute_hash(),
        }


@dataclass(frozen=True)
class DiscoveryDiff:
    """Deterministic diff computed by comparing existing vs. discovered models."""

    added: tuple[CatalogModelSpec, ...]
    updated: tuple[CatalogModelSpec, ...]
    deprecated: tuple[str, ...]
    unchanged: tuple[str, ...]


@dataclass(frozen=True)
class DiscoveryExecutionResult:
    """Structured result recorded for discovery history and failure tracking."""

    provider_slug: str
    trigger_type: str
    status: str  # completed | failed | skipped
    diff: DiscoveryDiff | None
    error_message: str | None = None
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    completed_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


def build_discovery_adapter(
    provider: ProviderRecord, settings: Settings
) -> BaseLLMProvider | None:
    """Construct a validated discovery adapter for free/local providers only."""
    if (
        settings.zero_paid_api_policy
        and (provider.requires_billing or not provider.free_tier_eligible)
    ):
        return None

    credential = settings.get_provider_credential(
        provider.slug, provider.credential_env_var
    )
    validation = AdapterValidator.validate(
        adapter_type=provider.adapter_type,
        protocol=provider.protocol,
        base_url=provider.base_url,
        auth_required=provider.auth_required,
        has_credential=bool(credential),
        requires_billing=provider.requires_billing,
        zero_paid_api_policy=settings.zero_paid_api_policy,
    )
    if not validation.valid:
        return None

    if provider.adapter_type == AdapterType.OLLAMA:
        return OllamaProvider(
            base_url=provider.base_url or settings.ollama_base_url,
            timeout_seconds=settings.discovery_timeout_seconds,
        )
    if provider.adapter_type == AdapterType.OPENAI_COMPATIBLE and provider.base_url:
        allowed_models = (
            tuple(settings.groq_free_models)
            if provider.slug == "groq" and settings.zero_paid_api_policy
            else ()
        )
        return OpenAICompatibleFreeAdapter(
            name=provider.slug,
            display_name=provider.display_name,
            base_url=provider.base_url,
            api_key=credential,
            allowed_models=allowed_models,
            timeout_seconds=settings.discovery_timeout_seconds,
        )
    return None


class ProviderDiscoveryService:
    """Discovers model additions, metadata updates, and removals safely."""

    @staticmethod
    def compute_diff(
        existing: list[ExistingModelSnapshot],
        discovered: list[CatalogModelSpec],
    ) -> DiscoveryDiff:
        """Compare existing registry entries against discovered catalog entries."""
        existing_by_id = {item.model_id: item for item in existing}
        discovered_by_id = {item.model_id: item for item in discovered}

        added: list[CatalogModelSpec] = []
        updated: list[CatalogModelSpec] = []
        unchanged: list[str] = []

        for model_id, spec in discovered_by_id.items():
            prev = existing_by_id.get(model_id)
            if prev is None:
                added.append(spec)
                continue

            new_hash = spec.compute_hash()
            if prev.metadata_hash != new_hash or prev.is_deprecated or not prev.is_available:
                updated.append(spec)
            else:
                unchanged.append(model_id)

        deprecated = [
            model_id
            for model_id, prev in existing_by_id.items()
            if model_id not in discovered_by_id and not prev.is_deprecated
        ]

        return DiscoveryDiff(
            added=tuple(added),
            updated=tuple(updated),
            deprecated=tuple(deprecated),
            unchanged=tuple(unchanged),
        )

    @staticmethod
    def _from_discovered_model(item: DiscoveredModel) -> CatalogModelSpec:
        return CatalogModelSpec(
            model_id=item.model_id,
            display_name=item.display_name or item.model_id,
            context_window=item.context_window,
            max_output_tokens=item.max_output_tokens,
            is_available=item.available,
            supports_streaming=item.supports_streaming,
            supports_tools=item.supports_tools,
            input_modalities=item.input_modalities,
            output_modalities=item.output_modalities,
            source=item.source,
        )

    async def run_discovery(
        self,
        *,
        provider_slug: str,
        discovery_source_type: str,
        existing_models: list[ExistingModelSnapshot],
        adapter: BaseLLMProvider | None = None,
        manual_catalog: list[CatalogModelSpec] | None = None,
        trigger_type: str = "manual",
    ) -> DiscoveryExecutionResult:
        """Execute discovery for either an API-capable adapter or manual catalog source."""
        started = datetime.now(timezone.utc)

        if discovery_source_type == "manual":
            if not manual_catalog:
                return DiscoveryExecutionResult(
                    provider_slug=provider_slug,
                    trigger_type=trigger_type,
                    status="skipped",
                    diff=None,
                    error_message="Provider requires manual catalog configuration; no entries provided.",
                    started_at=started,
                    completed_at=datetime.now(timezone.utc),
                )
            diff = self.compute_diff(existing_models, manual_catalog)
            return DiscoveryExecutionResult(
                provider_slug=provider_slug,
                trigger_type=trigger_type,
                status="completed",
                diff=diff,
                started_at=started,
                completed_at=datetime.now(timezone.utc),
            )

        if adapter is None:
            return DiscoveryExecutionResult(
                provider_slug=provider_slug,
                trigger_type=trigger_type,
                status="failed",
                diff=None,
                error_message="No verified free/local adapter configured for API discovery.",
                started_at=started,
                completed_at=datetime.now(timezone.utc),
            )

        try:
            if hasattr(adapter, "discover_catalog"):
                discovered_raw: list[DiscoveredModel] = await adapter.discover_catalog()  # type: ignore[attr-defined]
            else:
                reachable = await adapter.health_check()
                if not reachable:
                    raise DiscoveryFetchError(
                        "Provider endpoint unreachable or unconfigured during discovery."
                    )
                discovered_raw = await adapter.discover_models()
        except DiscoveryFetchError as exc:
            return DiscoveryExecutionResult(
                provider_slug=provider_slug,
                trigger_type=trigger_type,
                status="failed",
                diff=None,
                error_message=redact_sensitive_text(str(exc)),
                started_at=started,
                completed_at=datetime.now(timezone.utc),
            )
        except Exception as exc:
            return DiscoveryExecutionResult(
                provider_slug=provider_slug,
                trigger_type=trigger_type,
                status="failed",
                diff=None,
                error_message=f"Unexpected discovery error ({type(exc).__name__}).",
                started_at=started,
                completed_at=datetime.now(timezone.utc),
            )

        specs = [self._from_discovered_model(m) for m in discovered_raw]
        diff = self.compute_diff(existing_models, specs)
        return DiscoveryExecutionResult(
            provider_slug=provider_slug,
            trigger_type=trigger_type,
            status="completed",
            diff=diff,
            started_at=started,
            completed_at=datetime.now(timezone.utc),
        )

    async def sync_provider(
        self,
        *,
        session: AsyncSession,
        provider: ProviderRecord,
        settings: Settings,
        trigger_type: str = "manual",
        adapter_override: BaseLLMProvider | None = None,
        manual_catalog: list[CatalogModelSpec] | None = None,
    ) -> DiscoveryRunRecord:
        """Run discovery for a DB provider and atomically persist non-destructive sync."""
        repo = RegistryRepository(session)
        existing_records = await repo.get_models_for_provider(provider.id)
        existing_snapshots = [
            ExistingModelSnapshot(
                model_id=m.model_id,
                is_available=m.is_available,
                is_deprecated=m.is_deprecated,
                metadata_hash=m.metadata_hash,
            )
            for m in existing_records
        ]

        if settings.zero_paid_api_policy and (
            provider.requires_billing or not provider.free_tier_eligible
        ):
            now = datetime.now(timezone.utc)
            return await repo.apply_discovery_sync(
                provider=provider,
                trigger_type=trigger_type,
                status="skipped",
                started_at=now,
                completed_at=now,
                added_specs=[],
                updated_specs=[],
                deprecated_model_ids=[],
                error_message="Provider blocked by zero-paid-API policy.",
            )

        adapter = adapter_override or build_discovery_adapter(provider, settings)
        result = await self.run_discovery(
            provider_slug=provider.slug,
            discovery_source_type=provider.discovery_source_type,
            existing_models=existing_snapshots,
            adapter=adapter,
            manual_catalog=manual_catalog,
            trigger_type=trigger_type,
        )

        added = [s.to_sync_dict() for s in result.diff.added] if result.diff else []
        updated = [s.to_sync_dict() for s in result.diff.updated] if result.diff else []
        deprecated = list(result.diff.deprecated) if result.diff else []

        return await repo.apply_discovery_sync(
            provider=provider,
            trigger_type=trigger_type,
            status=result.status,
            started_at=result.started_at,
            completed_at=result.completed_at,
            added_specs=added,
            updated_specs=updated,
            deprecated_model_ids=deprecated,
            error_message=result.error_message,
        )
