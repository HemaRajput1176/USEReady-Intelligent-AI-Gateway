"""Unit tests for zero-paid-API provider registry, Ollama foundation, and BudgetGuard."""

import httpx

from app.core.config import Settings
from app.providers.base import ProviderConfigStatus, ProviderType
from app.providers.ollama import OllamaProvider
from app.providers.registry import build_provider_registry
from app.services.cost_quota import (
    BudgetGuard,
    PolicyDecisionReason,
    ProviderPricingRule,
    QuotaPolicy,
    UsageSnapshot,
)


def test_provider_registry_defaults_to_zero_paid_providers() -> None:
    """Verify supported providers are local/free-tier and unconfigured by default."""
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    registry = build_provider_registry(settings)

    names = [item.metadata.name for item in registry]
    assert names == ["ollama", "gemini", "groq", "huggingface"]

    by_name = {item.metadata.name: item for item in registry}
    assert by_name["huggingface"].config_status == ProviderConfigStatus.BLOCKED_BY_POLICY
    assert by_name["huggingface"].metadata.requires_billing is True

    for free_name in ("ollama", "gemini", "groq"):
        assert by_name[free_name].metadata.free_tier_eligible is True
        assert by_name[free_name].metadata.requires_billing is False
        assert by_name[free_name].config_status == ProviderConfigStatus.UNCONFIGURED

    ollama = by_name["ollama"]
    assert ollama.metadata.provider_type == ProviderType.LOCAL
    assert ollama.metadata.requires_auth is False


def test_provider_registry_reflects_configured_ollama_without_exposing_secrets() -> None:
    """Verify Ollama and hosted free-tier status reflects env flags safely."""
    settings = Settings(
        _env_file=None,
        ollama_enabled=True,
        ollama_base_url="http://localhost:11434",
        groq_enabled=True,
        groq_api_key="test-secret-do-not-leak",
    )
    registry = build_provider_registry(settings)
    by_name = {item.metadata.name: item for item in registry}

    assert by_name["ollama"].config_status == ProviderConfigStatus.CONFIGURED
    assert by_name["groq"].config_status == ProviderConfigStatus.CONFIGURED
    assert "test-secret-do-not-leak" not in by_name["groq"].detail


async def test_ollama_provider_handles_unreachable_daemon_gracefully() -> None:
    """Verify OllamaProvider never crashes when local daemon is not running."""
    provider = OllamaProvider(base_url="http://127.0.0.1:19999", timeout_seconds=0.2)
    result = await provider.check_health_detail()
    assert result.reachable is False
    assert result.error is not None
    assert await provider.discover_models() == []
    assert await provider.is_model_available("llama3.2:3b") is False


async def test_ollama_provider_parses_local_tags_without_network(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Verify local model discovery parses /api/tags payload cleanly."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/tags"
        return httpx.Response(
            200,
            json={
                "models": [
                    {"name": "llama3.2:3b", "size": 2019393189},
                    {"name": "qwen2.5:7b", "size": 4683075271},
                ]
            },
        )

    transport = httpx.MockTransport(handler)
    orig_client = httpx.AsyncClient

    def mocked_async_client(*args, **kwargs):  # type: ignore[no-untyped-def]
        kwargs["transport"] = transport
        return orig_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", mocked_async_client)

    provider = OllamaProvider(base_url="http://localhost:11434")
    health = await provider.check_health_detail()
    assert health.reachable is True
    assert health.discovered_model_count == 2
    assert await provider.is_model_available("llama3.2:3b") is True
    assert await provider.is_model_available("missing-model") is False


def test_budget_guard_blocks_paid_providers_and_exhausted_free_quotas() -> None:
    """Verify BudgetGuard enforces zero paid spending by default."""
    policy = QuotaPolicy(
        rpm_limit=30,
        tpm_limit=15000,
        daily_request_limit=1000,
        monthly_budget_usd=0.0,
        zero_paid_api_policy=True,
        allow_paid_providers=False,
    )

    paid_rule = ProviderPricingRule(
        provider="paid-api",
        model_id="paid-model",
        input_cost_per_1m_usd=2.5,
        output_cost_per_1m_usd=10.0,
        is_free_tier=False,
        requires_billing=True,
    )
    free_rule = ProviderPricingRule(
        provider="ollama",
        model_id="llama3.2:3b",
        input_cost_per_1m_usd=0.0,
        output_cost_per_1m_usd=0.0,
        is_free_tier=True,
        requires_billing=False,
    )

    blocked = BudgetGuard.evaluate_provider(paid_rule, policy, UsageSnapshot())
    assert blocked.allowed is False
    assert blocked.reason == PolicyDecisionReason.PAID_PROVIDER_BLOCKED

    exhausted = BudgetGuard.evaluate_provider(
        free_rule, policy, UsageSnapshot(free_quota_exhausted=True)
    )
    assert exhausted.allowed is False
    assert exhausted.reason == PolicyDecisionReason.FREE_QUOTA_EXHAUSTED

    allowed = BudgetGuard.evaluate_provider(free_rule, policy, UsageSnapshot(requests_today=5))
    assert allowed.allowed is True
    assert allowed.reason == PolicyDecisionReason.ALLOWED
