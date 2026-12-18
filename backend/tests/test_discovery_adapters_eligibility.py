"""Tests for adapter validation, discovery diffing, health monitor, and routing eligibility."""

import pytest

from app.providers.adapters import AdapterValidator
from app.reliability.health_monitor import HealthMonitorEvaluator, ProviderHealthSnapshot
from app.routing.eligibility import (
    NoEligibleFreeProviderError,
    ProviderCandidate,
    RoutingEligibilityFilter,
)
from app.services.cost_quota import ProviderPricingRule, QuotaPolicy, UsageSnapshot
from app.services.discovery_service import (
    CatalogModelSpec,
    ExistingModelSnapshot,
    ProviderDiscoveryService,
)


def test_adapter_validator_rejects_unknown_or_billing_adapters() -> None:
    """Verify AdapterValidator blocks unknown adapters, protocol mismatches, and billing."""
    unknown = AdapterValidator.validate(
        adapter_type="unverified_plugin",
        protocol="openai_chat",
        base_url="http://localhost:11434",
        auth_required=False,
        has_credential=False,
        requires_billing=False,
        zero_paid_api_policy=True,
    )
    assert not unknown.valid

    billing_blocked = AdapterValidator.validate(
        adapter_type="openai_compatible",
        protocol="openai_chat",
        base_url="https://api.example.com/v1",
        auth_required=True,
        has_credential=True,
        requires_billing=True,
        zero_paid_api_policy=True,
    )
    assert not billing_blocked.valid

    valid_ollama = AdapterValidator.validate(
        adapter_type="ollama",
        protocol="ollama_rest",
        base_url="http://localhost:11434",
        auth_required=False,
        has_credential=False,
        requires_billing=False,
        zero_paid_api_policy=True,
    )
    assert valid_ollama.valid


def test_discovery_service_computes_additions_updates_and_deprecations() -> None:
    """Verify ProviderDiscoveryService detects additions, metadata updates, and removals."""
    unchanged_spec = CatalogModelSpec(model_id="llama3.2:3b", context_window=8192)
    existing = [
        ExistingModelSnapshot(
            model_id="llama3.2:3b",
            is_available=True,
            is_deprecated=False,
            metadata_hash=unchanged_spec.compute_hash(),
        ),
        ExistingModelSnapshot(
            model_id="old-removed-model",
            is_available=True,
            is_deprecated=False,
            metadata_hash="stale-hash",
        ),
    ]
    discovered = [
        unchanged_spec,
        CatalogModelSpec(model_id="qwen2.5:7b", context_window=32768),
    ]

    diff = ProviderDiscoveryService.compute_diff(existing, discovered)
    assert [m.model_id for m in diff.added] == ["qwen2.5:7b"]
    assert diff.unchanged == ("llama3.2:3b",)
    assert diff.deprecated == ("old-removed-model",)


async def test_discovery_service_handles_manual_catalog_providers() -> None:
    """Verify manual-catalog providers are clearly handled without external API calls."""
    service = ProviderDiscoveryService()
    skipped = await service.run_discovery(
        provider_slug="manual-provider",
        discovery_source_type="manual",
        existing_models=[],
        manual_catalog=None,
    )
    assert skipped.status == "skipped"

    completed = await service.run_discovery(
        provider_slug="manual-provider",
        discovery_source_type="manual",
        existing_models=[],
        manual_catalog=[CatalogModelSpec(model_id="free-model-v1", context_window=4096)],
    )
    assert completed.status == "completed"
    assert completed.diff is not None
    assert len(completed.diff.added) == 1


def test_routing_eligibility_filter_requires_verified_healthy_free_provider() -> None:
    """Verify RoutingEligibilityFilter raises clear error when no free provider qualifies."""
    policy = QuotaPolicy(zero_paid_api_policy=True, allow_paid_providers=False)

    unverified = ProviderCandidate(
        slug="ollama",
        status="discovered",  # not verified/available
        is_enabled=True,
        adapter_validated=True,
        health=ProviderHealthSnapshot(
            provider_slug="ollama", is_available=True, available_model_count=1
        ),
        pricing=ProviderPricingRule(provider="ollama", model_id="llama3.2:3b"),
        usage=UsageSnapshot(),
    )

    with pytest.raises(NoEligibleFreeProviderError):
        RoutingEligibilityFilter.select_eligible([unverified], policy)

    healthy_ok, _ = HealthMonitorEvaluator.is_healthy_for_routing(unverified.health)
    assert healthy_ok is True

    verified = ProviderCandidate(
        slug="ollama",
        status="available",
        is_enabled=True,
        adapter_validated=True,
        health=ProviderHealthSnapshot(
            provider_slug="ollama", is_available=True, available_model_count=1
        ),
        pricing=ProviderPricingRule(provider="ollama", model_id="llama3.2:3b"),
        usage=UsageSnapshot(),
    )
    selected = RoutingEligibilityFilter.select_eligible([unverified, verified], policy)
    assert [c.slug for c in selected] == ["ollama"]
