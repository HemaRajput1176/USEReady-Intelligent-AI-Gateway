"""Provider configuration registry enforcing the zero-paid-API policy."""

from app.core.config import Settings
from app.providers.base import (
    ProviderConfigStatus,
    ProviderConfigSummary,
    ProviderMetadata,
    ProviderType,
)


def build_provider_registry(settings: Settings) -> list[ProviderConfigSummary]:
    """Build credential-free configuration summaries for supported providers.

    Does not make external network calls and never exposes API keys.
    Hugging Face Inference Providers (router.huggingface.co) currently provide $0
    free credits to standard Free accounts, so it is blocked under Zero-Paid-API Policy.
    """
    ollama_meta = ProviderMetadata(
        name="ollama",
        display_name="Ollama",
        provider_type=ProviderType.LOCAL,
        base_url=settings.ollama_base_url,
        model_identifiers=tuple(settings.ollama_default_models),
        requires_auth=False,
        free_tier_eligible=True,
        requires_billing=False,
        supports_streaming=True,
    )
    ollama_status = (
        ProviderConfigStatus.CONFIGURED
        if settings.ollama_enabled
        else ProviderConfigStatus.UNCONFIGURED
    )

    gemini_meta = ProviderMetadata(
        name="gemini",
        display_name="Google Gemini",
        provider_type=ProviderType.HOSTED,
        base_url=settings.gemini_base_url,
        model_identifiers=tuple(settings.gemini_free_models),
        requires_auth=True,
        free_tier_eligible=True,
        requires_billing=False,
        supports_streaming=True,
    )
    gemini_status = _resolve_hosted_free_status(
        enabled=settings.gemini_enabled,
        has_credential=bool(settings.gemini_api_key),
    )

    groq_meta = ProviderMetadata(
        name="groq",
        display_name="Groq",
        provider_type=ProviderType.HOSTED,
        base_url=settings.groq_base_url,
        model_identifiers=tuple(settings.groq_free_models),
        requires_auth=True,
        free_tier_eligible=True,
        requires_billing=False,
        supports_streaming=True,
    )
    groq_status = _resolve_hosted_free_status(
        enabled=settings.groq_enabled,
        has_credential=bool(settings.groq_api_key),
    )

    hf_meta = ProviderMetadata(
        name="huggingface",
        display_name="Hugging Face",
        provider_type=ProviderType.HOSTED,
        base_url=settings.huggingface_base_url,
        requires_auth=True,
        free_tier_eligible=False,
        requires_billing=True,
        supports_streaming=True,
    )

    return [
        ProviderConfigSummary(
            metadata=ollama_meta,
            config_status=ollama_status,
            health_check_supported=True,
            detail=(
                "Local Ollama enabled via OLLAMA_BASE_URL"
                if ollama_status == ProviderConfigStatus.CONFIGURED
                else "Local execution standby (OLLAMA_ENABLED=false)"
            ),
        ),
        ProviderConfigSummary(
            metadata=gemini_meta,
            config_status=gemini_status,
            health_check_supported=True,
            detail=_hosted_detail(gemini_status, "GEMINI_API_KEY"),
        ),
        ProviderConfigSummary(
            metadata=groq_meta,
            config_status=groq_status,
            health_check_supported=True,
            detail=_hosted_detail(groq_status, "GROQ_API_KEY"),
        ),
        ProviderConfigSummary(
            metadata=hf_meta,
            config_status=ProviderConfigStatus.BLOCKED_BY_POLICY,
            health_check_supported=False,
            detail=(
                "Blocked by Zero-Paid-API Policy: Hugging Face Inference Providers "
                "allots $0 free credits to standard free accounts (requires credits/PRO)."
            ),
        ),
    ]


def _resolve_hosted_free_status(
    *, enabled: bool, has_credential: bool
) -> ProviderConfigStatus:
    if not enabled or not has_credential:
        return ProviderConfigStatus.UNCONFIGURED
    return ProviderConfigStatus.CONFIGURED


def _hosted_detail(status: ProviderConfigStatus, env_var: str) -> str:
    if status == ProviderConfigStatus.CONFIGURED:
        return "Free-tier integration configured via environment variable"
    return f"Unconfigured integration ({env_var} not active)"
