"""Gateway orchestration service enforcing rate limits, BudgetGuard, circuit breakers, streaming, failover, and persistence."""

import asyncio
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
import os
import time
import uuid

from app.core.config import Settings
from app.core.exceptions import (
    BudgetRestrictionError,
    GatewayException,
    ModelUnavailableError,
    ProviderConfigurationError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    QuotaExhaustedError,
    RateLimitExhaustedError,
    UnsupportedFeatureError,
)
from app.core.logging import correlation_id_ctx, redact_sensitive_text, request_id_ctx
from app.core.security import SecretVault
from app.db.session import get_session_factory
from app.models.audit import AdminAuditLog
from app.models.saas import SaasPlanRecord
from app.providers.adapters import AdapterType, AdapterValidator, ProtocolType
from app.providers.execution import (
    BaseExecutionAdapter,
    GeminiFreeExecutionAdapter,
    NormalizedCompletionResult,
    OllamaExecutionAdapter,
    OpenAICompatibleExecutionAdapter,
    ProviderExecutionRequest,
    ProviderExecutor,
    ProviderMessageInput,
    StreamChunk,
)
from app.providers.ollama import OllamaProvider
from app.reliability.circuit_breaker import (
    RedisCircuitBreaker,
    is_circuit_tripping_error,
)
from app.reliability.health_monitor import HealthMonitorEvaluator, ProviderHealthSnapshot
from app.reliability.rate_limiter import (
    DistributedRateLimiter,
    RateLimitReservation,
    RateLimitScopeSpec,
    estimate_request_tokens,
)
from app.repositories.observability_repository import (
    AttemptInsertData,
    ObservabilityRepository,
)
from app.repositories.registry_repository import RegistryRepository
from app.repositories.routing_policy_repository import RoutingPolicyRepository
from app.repositories.saas_repository import SaasRepository
from app.routing.eligibility import NoEligibleFreeProviderError, ProviderCandidate
from app.services.cost_quota import (
    BudgetGuard,
    PolicyDecisionReason,
    ProviderPricingRule,
    QuotaPolicy,
    UsageSnapshot,
)
from app.services.entitlement_service import EffectiveEntitlements, EntitlementEngine
from app.services.usage_quota_service import QuotaAdmissionReservation, UsageQuotaService

logger = logging.getLogger("gateway.orchestrator")


@dataclass(frozen=True)
class ResolvedExecutionTarget:
    """Validated provider target ready for adapter dispatch."""

    candidate: ProviderCandidate
    adapter_type: str
    protocol: str
    base_url: str | None
    auth_required: bool
    credential: str | None
    provider_id: str | None = None
    model_id: str | None = None
    rpm_limit: int | None = None
    tpm_limit: int | None = None
    priority: int = 100


AdapterFactory = Callable[[ResolvedExecutionTarget, Settings], BaseExecutionAdapter]


def default_adapter_factory(
    target: ResolvedExecutionTarget, settings: Settings
) -> BaseExecutionAdapter:
    """Instantiate a verified execution adapter from resolved target metadata."""
    if target.adapter_type == AdapterType.OLLAMA:
        return OllamaExecutionAdapter(
            base_url=target.base_url or settings.ollama_base_url,
            timeout_seconds=settings.provider_execution_timeout_seconds,
        )
    if target.adapter_type == AdapterType.GEMINI_FREE:
        return GeminiFreeExecutionAdapter(
            base_url=target.base_url or settings.gemini_base_url,
            api_key=target.credential or settings.gemini_api_key,
            allowed_free_models=tuple(settings.gemini_free_models),
            timeout_seconds=settings.provider_execution_timeout_seconds,
        )
    if target.adapter_type == AdapterType.OPENAI_COMPATIBLE:
        if not target.base_url:
            raise ProviderConfigurationError(
                f"Base URL missing for provider '{target.candidate.slug}'."
            )
        allowed_free = (
            tuple(settings.groq_free_models)
            if target.candidate.slug == "groq" and settings.zero_paid_api_policy
            else ()
        )
        return OpenAICompatibleExecutionAdapter(
            provider_slug=target.candidate.slug,
            base_url=target.base_url,
            api_key=target.credential,
            allowed_free_models=allowed_free,
            verified_free_tier=(
                target.candidate.pricing.is_free_tier
                and not target.candidate.pricing.requires_billing
            ),
            timeout_seconds=settings.provider_execution_timeout_seconds,
        )
    raise ProviderConfigurationError(
        f"Execution adapter '{target.adapter_type}' is not supported under Zero-Paid-API Policy."
    )


def _map_attempt_status(exc: GatewayException) -> str:
    if isinstance(exc, ProviderTimeoutError):
        return "timed_out"
    if isinstance(exc, RateLimitExhaustedError):
        return "rate_limited"
    return "failed"


class GatewayService:
    """Coordinates rate limiting, BudgetGuard, eligibility, circuit breakers, execution, streaming, and persistence."""

    def __init__(
        self,
        adapter_factory: AdapterFactory = default_adapter_factory,
        rate_limiter: DistributedRateLimiter | None = None,
        circuit_breaker_factory: Callable[[Settings], RedisCircuitBreaker] | None = None,
    ) -> None:
        self._adapter_factory = adapter_factory
        self._rate_limiter = rate_limiter or DistributedRateLimiter()
        self._cb_factory = circuit_breaker_factory or (
            lambda s: RedisCircuitBreaker(settings=s)
        )

    @staticmethod
    def enforce_system_budget_policy(settings: Settings) -> QuotaPolicy:
        """Enforce mandatory zero-paid-budget settings before any routing occurs."""
        if (
            not settings.zero_paid_api_policy
            or settings.allow_paid_providers
            or settings.max_monthly_spend_usd > 0.0
        ):
            raise BudgetRestrictionError(
                "Paid providers and non-zero spend limits are disabled under the mandatory zero-paid-budget policy."
            )
        return QuotaPolicy(
            monthly_budget_usd=0.0,
            zero_paid_api_policy=True,
            allow_paid_providers=False,
        )

    async def _resolve_env_targets(
        self, model_id: str, settings: Settings
    ) -> list[ResolvedExecutionTarget]:
        """Resolve explicitly enabled local/free-tier env providers when DB has no matches."""
        targets: list[ResolvedExecutionTarget] = []

        if settings.ollama_enabled:
            ollama_ready = True
            if settings.ollama_default_models:
                ollama_ready = model_id in settings.ollama_default_models
            else:
                probe = OllamaProvider(
                    base_url=settings.ollama_base_url,
                    timeout_seconds=settings.dependency_probe_timeout_seconds,
                )
                health_res = await probe.check_health_detail()
                if not health_res.reachable:
                    ollama_ready = False
                elif not await probe.is_model_available(model_id):
                    ollama_ready = False

            if ollama_ready:
                targets.append(
                    ResolvedExecutionTarget(
                        candidate=ProviderCandidate(
                            slug="ollama",
                            status="available",
                            is_enabled=True,
                            adapter_validated=True,
                            health=ProviderHealthSnapshot(
                                provider_slug="ollama",
                                is_available=True,
                                available_model_count=1,
                            ),
                            pricing=ProviderPricingRule(
                                provider="ollama", model_id=model_id
                            ),
                            usage=UsageSnapshot(),
                        ),
                        adapter_type=AdapterType.OLLAMA,
                        protocol=ProtocolType.OLLAMA_REST,
                        base_url=settings.ollama_base_url,
                        auth_required=False,
                        credential=None,
                        model_id=model_id,
                    )
                )

        gemini_cred = settings.get_provider_credential("gemini", "GEMINI_API_KEY")
        if (
            settings.gemini_enabled
            and gemini_cred
            and (not settings.gemini_free_models or model_id in settings.gemini_free_models)
        ):
            is_free_model = True
            validation = AdapterValidator.validate(
                adapter_type=AdapterType.GEMINI_FREE,
                protocol=ProtocolType.GEMINI_REST,
                base_url=settings.gemini_base_url,
                auth_required=True,
                has_credential=bool(gemini_cred),
                requires_billing=not is_free_model,
                zero_paid_api_policy=settings.zero_paid_api_policy,
            )
            targets.append(
                ResolvedExecutionTarget(
                    candidate=ProviderCandidate(
                        slug="gemini",
                        status="verified",
                        is_enabled=True,
                        adapter_validated=validation.valid,
                        health=ProviderHealthSnapshot(
                            provider_slug="gemini",
                            is_available=validation.valid,
                            available_model_count=1 if is_free_model else 0,
                        ),
                        pricing=ProviderPricingRule(
                            provider="gemini",
                            model_id=model_id,
                            is_free_tier=is_free_model,
                            requires_billing=not is_free_model,
                        ),
                        usage=UsageSnapshot(),
                    ),
                    adapter_type=AdapterType.GEMINI_FREE,
                    protocol=ProtocolType.GEMINI_REST,
                    base_url=settings.gemini_base_url,
                    auth_required=True,
                    credential=gemini_cred,
                    model_id=model_id,
                )
            )

        groq_cred = settings.get_provider_credential("groq", "GROQ_API_KEY")
        if (
            settings.groq_enabled
            and groq_cred
            and (not settings.groq_free_models or model_id in settings.groq_free_models)
        ):
            is_free_model = True
            validation = AdapterValidator.validate(
                adapter_type=AdapterType.OPENAI_COMPATIBLE,
                protocol=ProtocolType.OPENAI_CHAT,
                base_url=settings.groq_base_url,
                auth_required=True,
                has_credential=bool(groq_cred),
                requires_billing=not is_free_model,
                zero_paid_api_policy=settings.zero_paid_api_policy,
            )
            targets.append(
                ResolvedExecutionTarget(
                    candidate=ProviderCandidate(
                        slug="groq",
                        status="verified",
                        is_enabled=True,
                        adapter_validated=validation.valid,
                        health=ProviderHealthSnapshot(
                            provider_slug="groq",
                            is_available=validation.valid and is_free_model,
                            available_model_count=1 if is_free_model else 0,
                        ),
                        pricing=ProviderPricingRule(
                            provider="groq",
                            model_id=model_id,
                            is_free_tier=is_free_model,
                            requires_billing=not is_free_model,
                        ),
                        usage=UsageSnapshot(),
                    ),
                    adapter_type=AdapterType.OPENAI_COMPATIBLE,
                    protocol=ProtocolType.OPENAI_CHAT,
                    base_url=settings.groq_base_url,
                    auth_required=True,
                    credential=groq_cred,
                    model_id=model_id,
                    rpm_limit=settings.groq_rpm_limit,
                    tpm_limit=settings.groq_tpm_limit,
                )
            )

        return targets

    async def _resolve_single_model_targets(
        self,
        model_id: str,
        settings: Settings,
        *,
        organization_id: str | None = None,
    ) -> list[ResolvedExecutionTarget]:
        """Resolve candidate provider targets for one model from tenant BYOK/DB first, then env config."""
        session_factory = get_session_factory()
        if session_factory is None or not settings.database_url:
            return await self._resolve_env_targets(model_id, settings)

        tenant_allowed_providers: set[str] | None = None
        tenant_byok_map: dict[str, object] = {}
        try:
            async with session_factory() as session:
                repo = RegistryRepository(session)
                rows = await repo.find_model_providers(model_id)
                if organization_id:
                    saas_repo = SaasRepository(session)
                    t_settings = await saas_repo.get_tenant_settings(organization_id)
                    if t_settings and t_settings.allowed_providers:
                        tenant_allowed_providers = {
                            str(p).strip().lower() for p in t_settings.allowed_providers
                        }
                    byok_list = await saas_repo.list_tenant_providers(organization_id)
                    tenant_byok_map = {cfg.provider_slug: cfg for cfg in byok_list}
        except Exception as exc:
            logger.warning(
                "Database model resolution unavailable (%s); falling back to env config.",
                type(exc).__name__,
            )
            return await self._resolve_env_targets(model_id, settings)

        if not rows and not tenant_byok_map:
            return await self._resolve_env_targets(model_id, settings)

        now = datetime.now(timezone.utc)
        targets: list[ResolvedExecutionTarget] = []
        vault = SecretVault.from_settings(settings)
        seen_slugs: set[str] = set()

        for provider, model, quota in rows:
            if (
                tenant_allowed_providers is not None
                and provider.slug.lower() not in tenant_allowed_providers
            ):
                continue
            byok_cfg = tenant_byok_map.get(provider.slug)
            credential = settings.get_provider_credential(
                provider.slug, provider.credential_env_var
            )
            base_url = provider.base_url
            is_enabled = provider.is_enabled
            target_priority = 100
            if byok_cfg is not None:
                seen_slugs.add(provider.slug)
                disabled_models = set(getattr(byok_cfg, "disabled_models", []) or [])
                allowed_models = list(getattr(byok_cfg, "allowed_models", []) or [])
                if model.model_id in disabled_models:
                    continue
                if allowed_models and model.model_id not in allowed_models:
                    continue

                base_url = byok_cfg.base_url  # type: ignore[attr-defined]
                target_priority = int(getattr(byok_cfg, "priority", 100) or 100)
                is_revoked = getattr(byok_cfg, "credential_revoked_at", None) is not None
                is_enabled = bool(byok_cfg.is_enabled) and (not is_revoked)  # type: ignore[attr-defined]
                enc_cred = getattr(byok_cfg, "encrypted_credential", None)

                # Tenant override must NEVER fall back to shared global env keys
                if is_revoked or not is_enabled:
                    credential = None
                elif enc_cred:
                    try:
                        credential = vault.decrypt(
                            enc_cred, aad=f"{organization_id}:{provider.slug}"
                        )
                    except ValueError:
                        logger.warning(
                            "BYOK credential decryption failed for org=%s provider=%s",
                            organization_id,
                            provider.slug,
                        )
                        credential = None
                elif getattr(byok_cfg, "auth_required", provider.auth_required):
                    credential = None

            validation = AdapterValidator.validate(
                adapter_type=provider.adapter_type,
                protocol=provider.protocol,
                base_url=base_url,
                auth_required=provider.auth_required,
                has_credential=bool(credential),
                requires_billing=provider.requires_billing,
                zero_paid_api_policy=settings.zero_paid_api_policy,
            )

            exhausted = bool(quota.free_quota_exhausted) if quota else False
            requests_today = quota.requests_today if quota else 0
            if quota and quota.quota_reset_at is not None:
                reset_at = (
                    quota.quota_reset_at.replace(tzinfo=timezone.utc)
                    if quota.quota_reset_at.tzinfo is None
                    else quota.quota_reset_at
                )
                if reset_at <= now:
                    exhausted = False
                    requests_today = 0

            usage = UsageSnapshot(
                requests_today=requests_today,
                prompt_tokens_total=quota.prompt_tokens_total if quota else 0,
                completion_tokens_total=quota.completion_tokens_total if quota else 0,
                estimated_monthly_spend_usd=(
                    quota.estimated_monthly_spend_usd if quota else 0.0
                ),
                free_quota_exhausted=exhausted,
            )
            pricing = ProviderPricingRule(
                provider=provider.slug,
                model_id=model.model_id,
                input_cost_per_1m_usd=provider.pricing_input_per_1m_usd,
                output_cost_per_1m_usd=provider.pricing_output_per_1m_usd,
                is_free_tier=provider.free_tier_eligible,
                requires_billing=provider.requires_billing,
            )
            health = ProviderHealthSnapshot(
                provider_slug=provider.slug,
                is_available=(
                    provider.status in {"verified", "available"} and model.is_available
                ),
                quota_exhausted=usage.free_quota_exhausted,
                available_model_count=1 if model.is_available else 0,
                last_checked_at=provider.last_health_check_at,
            )
            candidate = ProviderCandidate(
                slug=provider.slug,
                status=provider.status,
                is_enabled=is_enabled,
                adapter_validated=provider.adapter_validated and validation.valid,
                health=health,
                pricing=pricing,
                usage=usage,
            )
            targets.append(
                ResolvedExecutionTarget(
                    provider_id=provider.id,
                    model_id=model.model_id,
                    candidate=candidate,
                    adapter_type=provider.adapter_type,
                    protocol=provider.protocol,
                    base_url=base_url,
                    auth_required=provider.auth_required,
                    credential=credential,
                    rpm_limit=provider.rpm_limit,
                    tpm_limit=provider.tpm_limit,
                    priority=target_priority,
                )
            )
            seen_slugs.add(provider.slug)

        # Include custom tenant BYOK providers respecting enabled, revoked, disabled/allowed models & priority
        for slug, byok_cfg in tenant_byok_map.items():
            if slug in seen_slugs:
                continue
            if not getattr(byok_cfg, "is_enabled", True) or getattr(byok_cfg, "credential_revoked_at", None) is not None:
                continue
            if tenant_allowed_providers is not None and slug.lower() not in tenant_allowed_providers:
                continue
            disabled_models = set(getattr(byok_cfg, "disabled_models", []) or [])
            if model_id in disabled_models:
                continue
            allowed_models = list(getattr(byok_cfg, "allowed_models", []) or [])
            if allowed_models and model_id not in allowed_models:
                continue
            enc_cred = getattr(byok_cfg, "encrypted_credential", None)
            cred_val: str | None = None
            if enc_cred:
                try:
                    cred_val = vault.decrypt(enc_cred, aad=f"{organization_id}:{slug}")
                except ValueError:
                    logger.warning(
                        "BYOK credential decryption failed for custom provider org=%s provider=%s",
                        organization_id,
                        slug,
                    )
                    cred_val = None
            adapter_type = str(getattr(byok_cfg, "adapter_type", "openai_compatible"))
            if adapter_type == "gemini_free" and not settings.gemini_enabled:
                continue
            protocol = (
                ProtocolType.OLLAMA_REST
                if adapter_type == "ollama"
                else (
                    ProtocolType.GEMINI_REST
                    if adapter_type == "gemini_free"
                    else ProtocolType.OPENAI_CHAT
                )
            )
            auth_req = bool(getattr(byok_cfg, "auth_required", True))
            val = AdapterValidator.validate(
                adapter_type=adapter_type,
                protocol=protocol,
                base_url=str(getattr(byok_cfg, "base_url", "")),
                auth_required=auth_req,
                has_credential=bool(cred_val),
                requires_billing=bool(getattr(byok_cfg, "requires_billing", False)),
                zero_paid_api_policy=settings.zero_paid_api_policy,
            )
            targets.append(
                ResolvedExecutionTarget(
                    provider_id=None,
                    model_id=model_id,
                    candidate=ProviderCandidate(
                        slug=slug,
                        status="available" if val.valid else "misconfigured",
                        is_enabled=True,
                        adapter_validated=val.valid,
                        health=ProviderHealthSnapshot(
                            provider_slug=slug,
                            is_available=val.valid,
                            quota_exhausted=False,
                            available_model_count=1 if val.valid else 0,
                        ),
                        pricing=ProviderPricingRule(
                            provider=slug,
                            model_id=model_id,
                            is_free_tier=bool(getattr(byok_cfg, "free_tier_eligible", True)),
                            requires_billing=bool(getattr(byok_cfg, "requires_billing", False)),
                        ),
                        usage=UsageSnapshot(),
                    ),
                    adapter_type=adapter_type,
                    protocol=protocol,
                    base_url=str(getattr(byok_cfg, "base_url", "")),
                    auth_required=auth_req,
                    credential=cred_val,
                    priority=int(getattr(byok_cfg, "priority", 100) or 100),
                )
            )
        targets.sort(key=lambda t: t.priority)
        return targets

    async def resolve_targets(
        self,
        model_id: str,
        settings: Settings,
        *,
        explicit_provider: str | None = None,
        organization_id: str | None = None,
    ) -> list[ResolvedExecutionTarget]:
        """Resolve primary targets and optional free/local cross-provider fallback targets."""
        primary_targets = await self._resolve_single_model_targets(
            model_id, settings, organization_id=organization_id
        )
        if explicit_provider is not None:
            return [
                target
                for target in primary_targets
                if target.candidate.slug == explicit_provider
            ]

        active_policy = None
        tenant_fallback_model: str | None = None
        session_factory = get_session_factory()
        if session_factory is not None and settings.database_url:
            try:
                async with session_factory() as session:
                    policy_repo = RoutingPolicyRepository(session)
                    active_policy = await policy_repo.resolve_active_for_model(
                        model_id, organization_id=organization_id
                    )
                    if organization_id:
                        saas_repo = SaasRepository(session)
                        t_settings = await saas_repo.get_tenant_settings(organization_id)
                        if t_settings and t_settings.default_fallback_model:
                            tenant_fallback_model = t_settings.default_fallback_model
            except Exception:
                active_policy = None

        if active_policy is not None and active_policy.provider_priority:
            priority_index = {
                slug: idx for idx, slug in enumerate(active_policy.provider_priority)
            }
            primary_targets = sorted(
                primary_targets,
                key=lambda t: priority_index.get(t.candidate.slug, len(priority_index)),
            )

        if not settings.fallback_enabled:
            return primary_targets

        fallback_models = (
            list(active_policy.fallback_models)
            if active_policy is not None and active_policy.fallback_models
            else []
        )
        for route_model in settings.fallback_routes.get(model_id, []):
            if route_model not in fallback_models:
                fallback_models.append(route_model)
        eff_fallback_model = tenant_fallback_model or settings.default_fallback_model
        if (
            primary_targets
            and eff_fallback_model
            and eff_fallback_model != model_id
            and eff_fallback_model not in fallback_models
        ):
            fallback_models.append(eff_fallback_model)

        if not fallback_models:
            return primary_targets

        combined = list(primary_targets)
        seen_keys = {
            (target.candidate.slug, target.model_id or model_id)
            for target in combined
        }
        for fb_model in fallback_models:
            if not fb_model or fb_model == model_id:
                continue
            fb_targets = await self._resolve_single_model_targets(
                fb_model, settings, organization_id=organization_id
            )
            for target in fb_targets:
                key = (target.candidate.slug, target.model_id or fb_model)
                if key not in seen_keys:
                    seen_keys.add(key)
                    combined.append(target)
        return combined

    def select_eligible_targets(
        self,
        targets: list[ResolvedExecutionTarget],
        policy: QuotaPolicy,
    ) -> list[ResolvedExecutionTarget]:
        """Return ordered eligible targets passing verification, health, and BudgetGuard."""
        if not targets:
            raise NoEligibleFreeProviderError(
                "No verified and eligible free or local provider is configured for the requested model."
            )

        saw_paid_block = False
        saw_quota_exhausted = False
        saw_rate_limit = False
        eligible: list[ResolvedExecutionTarget] = []

        for target in targets:
            candidate = target.candidate
            if not candidate.is_enabled:
                continue

            budget = BudgetGuard.evaluate_provider(
                candidate.pricing, policy, candidate.usage
            )
            if not budget.allowed:
                if budget.reason in (
                    PolicyDecisionReason.PAID_PROVIDER_BLOCKED,
                    PolicyDecisionReason.BUDGET_CAP_REACHED,
                ):
                    saw_paid_block = True
                elif budget.reason == PolicyDecisionReason.FREE_QUOTA_EXHAUSTED:
                    saw_quota_exhausted = True
                elif budget.reason == PolicyDecisionReason.RATE_LIMIT_REACHED:
                    saw_rate_limit = True
                continue

            if not candidate.adapter_validated:
                continue
            if candidate.status not in {"verified", "available"}:
                continue

            healthy, _ = HealthMonitorEvaluator.is_healthy_for_routing(candidate.health)
            if not healthy:
                continue

            eligible.append(target)

        if eligible:
            return eligible

        if saw_paid_block and not (saw_quota_exhausted or saw_rate_limit):
            raise BudgetRestrictionError(
                "Requested model only resolved to paid providers, which are blocked by the zero-paid-budget policy."
            )
        if saw_quota_exhausted:
            raise QuotaExhaustedError(
                "All matching free-tier providers have exhausted their configured free quota."
            )
        if saw_rate_limit:
            raise RateLimitExhaustedError(
                "All matching free-tier providers have reached their rate limits."
            )

        raise NoEligibleFreeProviderError(
            "No verified and eligible free or local provider is available for the requested model."
        )

    def select_eligible_target(
        self,
        targets: list[ResolvedExecutionTarget],
        policy: QuotaPolicy,
    ) -> ResolvedExecutionTarget:
        """Select primary eligible target (compatibility helper)."""
        return self.select_eligible_targets(targets, policy)[0]

    @staticmethod
    async def _persist_execution_record(
        *,
        settings: Settings,
        request_id: str,
        correlation_id: str,
        api_key_id: str | None,
        requested_model: str,
        selected_provider: str | None,
        provider_request_id: str | None,
        status: str,
        http_status_code: int,
        requested_at: datetime,
        completed_at: datetime,
        total_duration_ms: float,
        input_tokens: int | None,
        output_tokens: int | None,
        total_tokens: int | None,
        usage_reported: bool,
        actual_cost_usd: float | None,
        error_category: str | None,
        sanitized_error_message: str | None,
        retry_count: int,
        fallback_triggered: bool,
        fallback_from_provider: str | None,
        is_streaming: bool,
        attempts: list[AttemptInsertData],
        organization_id: str | None = None,
        user_id: str | None = None,
    ) -> None:
        session_factory = get_session_factory()
        if session_factory is None or not settings.database_url:
            return

        try:
            async with session_factory() as session:
                async with session.begin():
                    repo = ObservabilityRepository(session)
                    await repo.create_request_with_attempts(
                        request_id=request_id,
                        correlation_id=correlation_id,
                        api_key_id=api_key_id,
                        organization_id=organization_id,
                        user_id=user_id,
                        requested_model=requested_model,
                        selected_provider=selected_provider,
                        provider_request_id=provider_request_id,
                        status=status,
                        http_status_code=http_status_code,
                        requested_at=requested_at,
                        completed_at=completed_at,
                        total_duration_ms=total_duration_ms,
                        input_tokens=input_tokens,
                        output_tokens=output_tokens,
                        total_tokens=total_tokens,
                        usage_reported=usage_reported,
                        actual_cost_usd=actual_cost_usd,
                        error_category=error_category,
                        sanitized_error_message=sanitized_error_message,
                        retry_count=retry_count,
                        fallback_triggered=fallback_triggered,
                        fallback_from_provider=fallback_from_provider,
                        is_streaming=is_streaming,
                        attempts=attempts,
                    )
        except Exception as exc:
            logger.warning(
                "Failed to persist request audit record (%s); response unaffected.",
                type(exc).__name__,
            )

    @staticmethod
    async def _record_provider_quota_event(
        *,
        settings: Settings,
        provider_slug: str,
        provider_id: str | None,
        increment_request: bool,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        actual_cost_usd: float | None = None,
        mark_exhausted: bool = False,
        reset_after_seconds: float | None = None,
    ) -> None:
        session_factory = get_session_factory()
        if session_factory is None or not settings.database_url:
            return
        try:
            async with session_factory() as session:
                async with session.begin():
                    repo = RegistryRepository(session)
                    await repo.record_provider_usage(
                        provider_slug=provider_slug,
                        provider_id=provider_id,
                        increment_request=increment_request,
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                        actual_cost_usd=actual_cost_usd,
                        mark_exhausted=mark_exhausted,
                        reset_after_seconds=reset_after_seconds,
                    )
        except Exception as exc:
            logger.warning(
                "Failed to persist provider quota update for '%s' (%s); execution unaffected.",
                provider_slug,
                type(exc).__name__,
            )

    async def _prepare_execution(
        self,
        *,
        model: str,
        messages: tuple[ProviderMessageInput, ...],
        max_tokens: int | None,
        settings: Settings,
        api_key_id: str | None,
        is_streaming: bool,
        req_id: str,
        corr_id: str,
        requested_at: datetime,
        total_start: float,
        explicit_provider: str | None = None,
        primary_provider_out: list[str] | None = None,
        key_rpm_limit: int | None = None,
        key_tpm_limit: int | None = None,
        organization_id: str | None = None,
        user_id: str | None = None,
        subject: str = "system",
    ) -> tuple[
        RateLimitReservation,
        list[ResolvedExecutionTarget],
        int,
        QuotaAdmissionReservation | None,
    ]:
        token_estimate = estimate_request_tokens(messages, max_tokens)
        key_scope_id = api_key_id or "anonymous"

        entitlement: EffectiveEntitlements | None = None
        quota_reservation: QuotaAdmissionReservation | None = None
        concurrency_acquired = False
        gateway_reservation: RateLimitReservation | None = None

        session_factory = get_session_factory()
        try:
            if organization_id and session_factory is not None:
                async with UsageQuotaService._org_lock(organization_id):
                    async with session_factory() as session:
                        async with session.begin():
                            entitlement = await EntitlementEngine.resolve_effective_entitlements(
                                session, organization_id, use_cache=True
                            )
                            if is_streaming:
                                EntitlementEngine.assert_feature_enabled(
                                    entitlement, "streaming"
                                )
                            EntitlementEngine.assert_model_and_provider_allowed(
                                entitlement,
                                provider_slug=explicit_provider,
                                model_id=model,
                            )
                            plan_stub = SaasPlanRecord(
                                id=entitlement.plan_id,
                                slug=entitlement.plan_slug,
                                name=entitlement.plan_name,
                                monthly_request_quota=entitlement.monthly_request_quota,
                                monthly_token_quota=entitlement.monthly_token_quota,
                                rpm_limit=entitlement.rpm_limit,
                                tpm_limit=entitlement.tpm_limit,
                            )
                            quota_reservation = (
                                await UsageQuotaService.reserve_execution_quota(
                                    session,
                                    organization_id=organization_id,
                                    plan=plan_stub,
                                    estimated_tokens=token_estimate.estimated_tokens,
                                    request_id=req_id,
                                )
                            )
                            await UsageQuotaService.acquire_concurrency_slot(
                                settings=settings,
                                session=session,
                                organization_id=organization_id,
                                request_id=req_id,
                                max_concurrent_requests=entitlement.max_concurrent_requests,
                                period_key=quota_reservation.period_key,
                            )
                            concurrency_acquired = True

            org_plan_rpm = entitlement.rpm_limit if entitlement else None
            org_plan_tpm = entitlement.tpm_limit if entitlement else None

            if organization_id:
                gateway_scopes = [
                    RateLimitScopeSpec(
                        scope_name="global",
                        rpm_limit=settings.rate_limit_global_rpm,
                        tpm_limit=settings.rate_limit_global_tpm,
                    ),
                    RateLimitScopeSpec(
                        scope_name=f"org:{organization_id}",
                        rpm_limit=org_plan_rpm or settings.rate_limit_global_rpm,
                        tpm_limit=org_plan_tpm or settings.rate_limit_global_tpm,
                    ),
                    RateLimitScopeSpec(
                        scope_name=f"org:{organization_id}:key:{key_scope_id}",
                        rpm_limit=(
                            key_rpm_limit
                            or org_plan_rpm
                            or settings.rate_limit_default_key_rpm
                        ),
                        tpm_limit=(
                            key_tpm_limit
                            or org_plan_tpm
                            or settings.rate_limit_default_key_tpm
                        ),
                    ),
                ]
            else:
                gateway_scopes = [
                    RateLimitScopeSpec(
                        scope_name="global",
                        rpm_limit=settings.rate_limit_global_rpm,
                        tpm_limit=settings.rate_limit_global_tpm,
                    ),
                    RateLimitScopeSpec(
                        scope_name=f"key:{key_scope_id}",
                        rpm_limit=key_rpm_limit or settings.rate_limit_default_key_rpm,
                        tpm_limit=key_tpm_limit or settings.rate_limit_default_key_tpm,
                    ),
                ]

            gateway_reservation = await self._rate_limiter.check_and_reserve(
                settings=settings,
                scopes=gateway_scopes,
                estimated_tokens=token_estimate.estimated_tokens,
                estimate_source=token_estimate.estimate_source,
            )
            policy = self.enforce_system_budget_policy(settings)
            resolve_kwargs: dict[str, object] = {}
            if explicit_provider is not None:
                resolve_kwargs["explicit_provider"] = explicit_provider
            if organization_id is not None:
                resolve_kwargs["organization_id"] = organization_id
            targets = await self.resolve_targets(model, settings, **resolve_kwargs)  # type: ignore[arg-type]
            if entitlement is not None and (entitlement.allowed_providers or entitlement.allowed_models):
                targets = [
                    t
                    for t in targets
                    if (
                        not entitlement.allowed_providers
                        or t.candidate.slug.lower() in entitlement.allowed_providers
                    )
                    and (
                        not entitlement.allowed_models
                        or (t.model_id or model) in entitlement.allowed_models
                    )
                ]
            if primary_provider_out is not None:
                primary_provider_out.extend(
                    t.candidate.slug
                    for t in targets
                    if (t.model_id or model) == model
                )
            eligible_targets = self.select_eligible_targets(targets, policy)[
                : max(1, settings.max_provider_attempts)
            ]
            return (
                gateway_reservation,
                eligible_targets,
                token_estimate.estimated_tokens,
                quota_reservation,
            )
        except GatewayException as exc:
            if concurrency_acquired and organization_id:
                await UsageQuotaService.release_concurrency_slot(
                    settings=settings,
                    organization_id=organization_id,
                    request_id=req_id,
                )
            if (quota_reservation is not None or exc.status_code == 429) and session_factory is not None and organization_id:
                try:
                    async with UsageQuotaService._org_lock(organization_id):
                        async with session_factory() as session:
                            async with session.begin():
                                if quota_reservation is not None:
                                    await UsageQuotaService.release_reserved_quota(
                                        session,
                                        organization_id=quota_reservation.organization_id,
                                        period_key=quota_reservation.period_key,
                                        reserved_tokens=quota_reservation.reserved_tokens,
                                    )
                                if exc.status_code == 429:
                                    session.add(
                                        AdminAuditLog(
                                            organization_id=organization_id,
                                            action="saas.rate_limit.exceeded"
                                            if exc.error_code == "rate_limit_exhausted"
                                            else "saas.quota.exceeded",
                                            target_type="organization",
                                            target_id=str(organization_id),
                                            actor_subject=subject[:64],
                                            actor_user_id=user_id,
                                            actor_key_id=api_key_id,
                                            request_id=req_id,
                                            detail=redact_sensitive_text(exc.message),
                                        )
                                    )
                except Exception:
                    pass
            if gateway_reservation is not None:
                await self._rate_limiter.release_tokens_on_failure(
                    settings=settings,
                    reservation=gateway_reservation,
                    release_rpm=False,
                )
            await self._persist_execution_record(
                settings=settings,
                request_id=req_id,
                correlation_id=corr_id,
                api_key_id=api_key_id,
                organization_id=organization_id,
                user_id=user_id,
                requested_model=model,
                selected_provider=None,
                provider_request_id=None,
                status="rejected" if exc.status_code < 500 else "failed",
                http_status_code=exc.status_code,
                requested_at=requested_at,
                completed_at=datetime.now(timezone.utc),
                total_duration_ms=round((time.perf_counter() - total_start) * 1000, 2),
                input_tokens=None,
                output_tokens=None,
                total_tokens=None,
                usage_reported=False,
                actual_cost_usd=None,
                error_category=exc.error_code,
                sanitized_error_message=redact_sensitive_text(exc.message),
                retry_count=0,
                fallback_triggered=False,
                fallback_from_provider=None,
                is_streaming=is_streaming,
                attempts=[],
            )
            raise
        except Exception:
            if concurrency_acquired and organization_id:
                await UsageQuotaService.release_concurrency_slot(
                    settings=settings,
                    organization_id=organization_id,
                    request_id=req_id,
                )
            if quota_reservation is not None and session_factory is not None:
                try:
                    async with session_factory() as session:
                        async with session.begin():
                            await UsageQuotaService.release_reserved_quota(
                                session,
                                organization_id=quota_reservation.organization_id,
                                period_key=quota_reservation.period_key,
                                reserved_tokens=quota_reservation.reserved_tokens,
                            )
                except Exception:
                    pass
            if gateway_reservation is not None:
                await self._rate_limiter.release_tokens_on_failure(
                    settings=settings,
                    reservation=gateway_reservation,
                    release_rpm=False,
                )
            raise

    @staticmethod
    async def _commit_or_release_org_usage(
        *,
        settings: Settings,
        quota_reservation: QuotaAdmissionReservation | None,
        organization_id: str | None,
        req_id: str,
        api_key_id: str | None,
        user_id: str | None,
        provider: str | None,
        model: str,
        request_status: str,
        execution_outcome: str,
        input_tokens: int | None,
        output_tokens: int | None,
        total_tokens: int | None,
        usage_reported: bool,
        requested_at: datetime,
        entered_upstream: bool,
    ) -> None:
        session_factory = get_session_factory()
        if quota_reservation is None or not organization_id or session_factory is None:
            return
        try:
            async with UsageQuotaService._org_lock(organization_id):
                async with session_factory() as session:
                    async with session.begin():
                        if entered_upstream:
                            await UsageQuotaService.commit_request_usage(
                                session,
                                organization_id=organization_id,
                                request_id=req_id,
                                api_key_id=api_key_id,
                                user_id=user_id,
                                provider=provider,
                                model=model,
                                request_status=request_status,
                                execution_outcome=execution_outcome,
                                input_tokens=input_tokens,
                                output_tokens=output_tokens,
                                total_tokens=total_tokens,
                                usage_reported=usage_reported,
                                reserved_tokens=quota_reservation.reserved_tokens,
                                period_key=quota_reservation.period_key,
                                request_timestamp=requested_at,
                                counted_against_quota=True,
                            )
                        else:
                            await UsageQuotaService.release_reserved_quota(
                                session,
                                organization_id=quota_reservation.organization_id,
                                period_key=quota_reservation.period_key,
                                reserved_tokens=quota_reservation.reserved_tokens,
                            )
        except Exception as exc:
            logger.warning(
                "Failed to finalize tenant usage accounting (%s); gateway response unaffected.",
                type(exc).__name__,
            )

    async def execute_chat_completion(
        self,
        *,
        model: str,
        messages: tuple[ProviderMessageInput, ...],
        temperature: float,
        max_tokens: int | None,
        settings: Settings,
        subject: str,
        api_key_id: str | None = None,
        organization_id: str | None = None,
        user_id: str | None = None,
        is_streaming: bool = False,
        explicit_provider: str | None = None,
        key_rpm_limit: int | None = None,
        key_tpm_limit: int | None = None,
    ) -> NormalizedCompletionResult:
        """Run full lifecycle: Rate Limit -> BudgetGuard -> Eligibility -> Circuit Breaker -> Execute -> Reconcile -> Persist."""
        req_id = request_id_ctx.get()
        if not req_id or req_id == "-":
            req_id = str(uuid.uuid4())
        corr_id = correlation_id_ctx.get()
        if not corr_id or corr_id == "-":
            corr_id = req_id
        requested_at = datetime.now(timezone.utc)
        total_start = time.perf_counter()

        primary_providers: list[str] = []
        gateway_reservation, eligible_targets, estimated_tokens, quota_reservation = (
            await self._prepare_execution(
                model=model,
                messages=messages,
                max_tokens=max_tokens,
                settings=settings,
                api_key_id=api_key_id,
                organization_id=organization_id,
                user_id=user_id,
                is_streaming=is_streaming,
                req_id=req_id,
                corr_id=corr_id,
                requested_at=requested_at,
                total_start=total_start,
                explicit_provider=explicit_provider,
                primary_provider_out=primary_providers,
                key_rpm_limit=key_rpm_limit,
                key_tpm_limit=key_tpm_limit,
                subject=subject,
            )
        )

        circuit_breaker = self._cb_factory(settings)
        attempts: list[AttemptInsertData] = []
        fallback_from_provider: str | None = None
        fallback_triggered = False
        last_error: GatewayException | None = None
        saw_open_circuit = False
        max_circuit_retry_after = 0

        try:
            for target in eligible_targets:
                slug = target.candidate.slug
                target_model = target.model_id or model

                allowance = await circuit_breaker.allow_request(slug)
                if not allowance.allowed:
                    saw_open_circuit = True
                    max_circuit_retry_after = max(
                        max_circuit_retry_after, allowance.retry_after_seconds
                    )
                    if fallback_from_provider is None and len(eligible_targets) > 1:
                        fallback_from_provider = slug
                    continue

                provider_reservation: RateLimitReservation | None = None
                try:
                    provider_reservation = await self._rate_limiter.check_and_reserve(
                        settings=settings,
                        scopes=[
                            RateLimitScopeSpec(
                                scope_name=f"provider:{slug}",
                                rpm_limit=(
                                    target.rpm_limit or settings.rate_limit_default_provider_rpm
                                ),
                                tpm_limit=(
                                    target.tpm_limit or settings.rate_limit_default_provider_tpm
                                ),
                            )
                        ],
                        estimated_tokens=estimated_tokens,
                        estimate_source="gateway_reservation",
                    )
                except GatewayException as exc:
                    last_error = exc
                    if fallback_from_provider is None and len(eligible_targets) > 1:
                        fallback_from_provider = slug
                    continue

                seq = len(attempts) + 1
                crossed_fallback_model = target_model != model
                if crossed_fallback_model and fallback_from_provider is None and primary_providers:
                    fallback_from_provider = primary_providers[0]
                is_fallback_attempt = (
                    seq > 1 or fallback_from_provider is not None or crossed_fallback_model
                )
                if is_fallback_attempt:
                    fallback_triggered = True

                attempted_at = datetime.now(timezone.utc)
                attempt_start = time.perf_counter()

                try:
                    adapter = self._adapter_factory(target, settings)
                    exec_request = ProviderExecutionRequest(
                        provider_slug=slug,
                        model_id=target_model,
                        messages=messages,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        timeout_seconds=settings.provider_execution_timeout_seconds,
                        request_id=req_id,
                    )
                    result = await ProviderExecutor.execute(
                        adapter,
                        exec_request,
                        max_retries=settings.provider_transient_retries,
                    )
                except GatewayException as exc:
                    last_error = exc
                    if isinstance(exc, QuotaExhaustedError):
                        await self._record_provider_quota_event(
                            settings=settings,
                            provider_slug=slug,
                            provider_id=target.provider_id,
                            increment_request=False,
                            mark_exhausted=True,
                            reset_after_seconds=exc.retry_after_seconds,
                        )
                    if is_circuit_tripping_error(exc):
                        await circuit_breaker.record_failure(slug, reason=exc.error_code)
                    if provider_reservation is not None:
                        await self._rate_limiter.release_tokens_on_failure(
                            settings=settings,
                            reservation=provider_reservation,
                            release_rpm=False,
                        )
                    if fallback_from_provider is None and len(eligible_targets) > 1:
                        fallback_from_provider = slug
                    attempts.append(
                        AttemptInsertData(
                            provider_id=target.provider_id,
                            provider_slug=slug,
                            model_id=target_model,
                            attempt_sequence=seq,
                            attempted_at=attempted_at,
                            completed_at=datetime.now(timezone.utc),
                            duration_ms=round((time.perf_counter() - attempt_start) * 1000, 2),
                            status=_map_attempt_status(exc),
                            http_status_code=exc.upstream_status_code,
                            failure_category=exc.error_code,
                            sanitized_failure_reason=redact_sensitive_text(exc.message),
                            fallback_triggered=is_fallback_attempt,
                            succeeded=False,
                        )
                    )
                    continue

                await circuit_breaker.record_success(slug)
                await self._rate_limiter.reconcile_tokens(
                    settings=settings,
                    reservation=gateway_reservation,
                    actual_total_tokens=result.total_tokens,
                    usage_reported=result.usage_reported,
                )
                if provider_reservation is not None:
                    await self._rate_limiter.reconcile_tokens(
                        settings=settings,
                        reservation=provider_reservation,
                        actual_total_tokens=result.total_tokens,
                        usage_reported=result.usage_reported,
                    )

                rl = result.rate_limits
                mark_exhausted = bool(rl and rl.remaining_requests == 0)
                reset_after = (
                    rl.reset_requests_seconds or (float(rl.retry_after_seconds) if rl.retry_after_seconds else None)
                    if rl
                    else None
                )
                await self._record_provider_quota_event(
                    settings=settings,
                    provider_slug=slug,
                    provider_id=target.provider_id,
                    increment_request=True,
                    prompt_tokens=result.prompt_tokens,
                    completion_tokens=result.completion_tokens,
                    actual_cost_usd=result.actual_cost_usd,
                    mark_exhausted=mark_exhausted,
                    reset_after_seconds=reset_after,
                )

                completed_at = datetime.now(timezone.utc)
                attempts.append(
                    AttemptInsertData(
                        provider_id=target.provider_id,
                        provider_slug=slug,
                        model_id=target_model,
                        attempt_sequence=seq,
                        attempted_at=attempted_at,
                        completed_at=completed_at,
                        duration_ms=result.latency_ms,
                        status="succeeded",
                        http_status_code=200,
                        failure_category=None,
                        sanitized_failure_reason=None,
                        fallback_triggered=is_fallback_attempt,
                        succeeded=True,
                        provider_request_id=result.provider_request_id,
                    )
                )
                await self._persist_execution_record(
                    settings=settings,
                    request_id=req_id,
                    correlation_id=corr_id,
                    api_key_id=api_key_id,
                    organization_id=organization_id,
                    user_id=user_id,
                    requested_model=model,
                    selected_provider=result.provider,
                    provider_request_id=result.provider_request_id,
                    status="succeeded",
                    http_status_code=200,
                    requested_at=requested_at,
                    completed_at=completed_at,
                    total_duration_ms=round((time.perf_counter() - total_start) * 1000, 2),
                    input_tokens=result.prompt_tokens,
                    output_tokens=result.completion_tokens,
                    total_tokens=result.total_tokens,
                    usage_reported=result.usage_reported,
                    actual_cost_usd=result.actual_cost_usd,
                    error_category=None,
                    sanitized_error_message=None,
                    retry_count=max(0, seq - 1),
                    fallback_triggered=fallback_triggered,
                    fallback_from_provider=fallback_from_provider if fallback_triggered else None,
                    is_streaming=is_streaming,
                    attempts=attempts,
                )
                await self._commit_or_release_org_usage(
                    settings=settings,
                    quota_reservation=quota_reservation,
                    organization_id=organization_id,
                    req_id=req_id,
                    api_key_id=api_key_id,
                    user_id=user_id,
                    provider=result.provider,
                    model=result.model or model,
                    request_status="succeeded",
                    execution_outcome="succeeded",
                    input_tokens=result.prompt_tokens,
                    output_tokens=result.completion_tokens,
                    total_tokens=result.total_tokens,
                    usage_reported=result.usage_reported,
                    requested_at=requested_at,
                    entered_upstream=True,
                )
                logger.info(
                    "Chat completion executed provider=%s model=%s subject=%s usage_reported=%s tokens=%s attempts=%d latency_ms=%.2f rl_req=%s/%s rl_tok=%s/%s",
                    result.provider,
                    result.model,
                    subject,
                    result.usage_reported,
                    result.total_tokens,
                    seq,
                    result.latency_ms,
                    rl.remaining_requests if rl else None,
                    rl.limit_requests if rl else None,
                    rl.remaining_tokens if rl else None,
                    rl.limit_tokens if rl else None,
                )
                return result

            await self._rate_limiter.release_tokens_on_failure(
                settings=settings,
                reservation=gateway_reservation,
                release_rpm=False,
            )

            if last_error is None and saw_open_circuit:
                last_error = ProviderUnavailableError(
                    "All eligible providers currently have open circuit breakers."
                )
                last_error.retry_after_seconds = max_circuit_retry_after or None

            assert last_error is not None
            await self._persist_execution_record(
                settings=settings,
                request_id=req_id,
                correlation_id=corr_id,
                api_key_id=api_key_id,
                organization_id=organization_id,
                user_id=user_id,
                requested_model=model,
                selected_provider=None,
                provider_request_id=None,
                status="failed",
                http_status_code=last_error.status_code,
                requested_at=requested_at,
                completed_at=datetime.now(timezone.utc),
                total_duration_ms=round((time.perf_counter() - total_start) * 1000, 2),
                input_tokens=None,
                output_tokens=None,
                total_tokens=None,
                usage_reported=False,
                actual_cost_usd=None,
                error_category=last_error.error_code,
                sanitized_error_message=redact_sensitive_text(last_error.message),
                retry_count=max(0, len(attempts) - 1),
                fallback_triggered=fallback_triggered,
                fallback_from_provider=fallback_from_provider if fallback_triggered else None,
                is_streaming=is_streaming,
                attempts=attempts,
            )
            await self._commit_or_release_org_usage(
                settings=settings,
                quota_reservation=quota_reservation,
                organization_id=organization_id,
                req_id=req_id,
                api_key_id=api_key_id,
                user_id=user_id,
                provider=attempts[-1].provider_slug if attempts else None,
                model=model,
                request_status="failed",
                execution_outcome="failed",
                input_tokens=None,
                output_tokens=None,
                total_tokens=None,
                usage_reported=False,
                requested_at=requested_at,
                entered_upstream=bool(attempts),
            )
            raise last_error
        finally:
            if quota_reservation is not None and organization_id:
                await UsageQuotaService.release_concurrency_slot(
                    settings=settings,
                    organization_id=organization_id,
                    request_id=req_id,
                )

    async def start_chat_stream(
        self,
        *,
        model: str,
        messages: tuple[ProviderMessageInput, ...],
        temperature: float,
        max_tokens: int | None,
        settings: Settings,
        subject: str,
        api_key_id: str | None = None,
        organization_id: str | None = None,
        user_id: str | None = None,
        explicit_provider: str | None = None,
        key_rpm_limit: int | None = None,
        key_tpm_limit: int | None = None,
    ) -> AsyncIterator[str]:
        """Prepare real SSE streaming with pre-stream failover and clean disconnect/usage persistence."""
        req_id = request_id_ctx.get()
        if not req_id or req_id == "-":
            req_id = str(uuid.uuid4())
        corr_id = correlation_id_ctx.get()
        if not corr_id or corr_id == "-":
            corr_id = req_id
        requested_at = datetime.now(timezone.utc)
        total_start = time.perf_counter()

        primary_providers: list[str] = []
        gateway_reservation, eligible_targets, estimated_tokens, quota_reservation = (
            await self._prepare_execution(
                model=model,
                messages=messages,
                max_tokens=max_tokens,
                settings=settings,
                api_key_id=api_key_id,
                organization_id=organization_id,
                user_id=user_id,
                is_streaming=True,
                req_id=req_id,
                corr_id=corr_id,
                requested_at=requested_at,
                total_start=total_start,
                explicit_provider=explicit_provider,
                primary_provider_out=primary_providers,
                key_rpm_limit=key_rpm_limit,
                key_tpm_limit=key_tpm_limit,
                subject=subject,
            )
        )

        circuit_breaker = self._cb_factory(settings)
        attempts: list[AttemptInsertData] = []
        fallback_from_provider: str | None = None
        fallback_triggered = False
        last_error: GatewayException | None = None
        saw_open_circuit = False

        selected_target: ResolvedExecutionTarget | None = None
        selected_target_model: str = model
        selected_prov_res: RateLimitReservation | None = None
        selected_stream_iter: AsyncIterator[StreamChunk] | None = None
        first_chunk: StreamChunk | None = None
        selected_seq = 0
        selected_attempted_at = datetime.now(timezone.utc)
        selected_attempt_start = time.perf_counter()

        # Acquire first chunk before returning HTTP 200 SSE stream so pre-stream failures trigger failover
        for target in eligible_targets:
            slug = target.candidate.slug
            target_model = target.model_id or model

            allowance = await circuit_breaker.allow_request(slug)
            if not allowance.allowed:
                saw_open_circuit = True
                if fallback_from_provider is None and len(eligible_targets) > 1:
                    fallback_from_provider = slug
                continue

            adapter = self._adapter_factory(target, settings)
            if not adapter.supports_streaming:
                last_error = UnsupportedFeatureError(
                    f"Provider '{slug}' does not support streaming responses."
                )
                continue

            provider_reservation: RateLimitReservation | None = None
            try:
                provider_reservation = await self._rate_limiter.check_and_reserve(
                    settings=settings,
                    scopes=[
                        RateLimitScopeSpec(
                            scope_name=f"provider:{slug}",
                            rpm_limit=(
                                target.rpm_limit or settings.rate_limit_default_provider_rpm
                            ),
                            tpm_limit=(
                                target.tpm_limit or settings.rate_limit_default_provider_tpm
                            ),
                        )
                    ],
                    estimated_tokens=estimated_tokens,
                    estimate_source="gateway_stream_reservation",
                )
            except GatewayException as exc:
                last_error = exc
                continue

            seq = len(attempts) + 1
            crossed_fallback_model = target_model != model
            if crossed_fallback_model and fallback_from_provider is None and primary_providers:
                fallback_from_provider = primary_providers[0]
            is_fallback_attempt = (
                seq > 1 or fallback_from_provider is not None or crossed_fallback_model
            )
            if is_fallback_attempt:
                fallback_triggered = True

            attempted_at = datetime.now(timezone.utc)
            attempt_start = time.perf_counter()
            exec_request = ProviderExecutionRequest(
                provider_slug=slug,
                model_id=target_model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                timeout_seconds=settings.provider_execution_timeout_seconds,
                request_id=req_id,
            )

            stream_iter = ProviderExecutor.stream(adapter, exec_request)
            try:
                first = await anext(stream_iter)
            except StopAsyncIteration:
                first = StreamChunk(content="", finish_reason="stop")
            except GatewayException as exc:
                await stream_iter.aclose()  # type: ignore[attr-defined]
                last_error = exc
                if isinstance(exc, QuotaExhaustedError):
                    await self._record_provider_quota_event(
                        settings=settings,
                        provider_slug=slug,
                        provider_id=target.provider_id,
                        increment_request=False,
                        mark_exhausted=True,
                        reset_after_seconds=exc.retry_after_seconds,
                    )
                if is_circuit_tripping_error(exc):
                    await circuit_breaker.record_failure(slug, reason=exc.error_code)
                if provider_reservation is not None:
                    await self._rate_limiter.release_tokens_on_failure(
                        settings=settings,
                        reservation=provider_reservation,
                        release_rpm=False,
                    )
                if fallback_from_provider is None and len(eligible_targets) > 1:
                    fallback_from_provider = slug
                attempts.append(
                    AttemptInsertData(
                        provider_id=target.provider_id,
                        provider_slug=slug,
                        model_id=target_model,
                        attempt_sequence=seq,
                        attempted_at=attempted_at,
                        completed_at=datetime.now(timezone.utc),
                        duration_ms=round((time.perf_counter() - attempt_start) * 1000, 2),
                        status=_map_attempt_status(exc),
                        http_status_code=exc.upstream_status_code,
                        failure_category=exc.error_code,
                        sanitized_failure_reason=redact_sensitive_text(exc.message),
                        fallback_triggered=is_fallback_attempt,
                        succeeded=False,
                    )
                )
                continue

            selected_target = target
            selected_target_model = target_model
            selected_prov_res = provider_reservation
            selected_stream_iter = stream_iter
            first_chunk = first
            selected_seq = seq
            selected_attempted_at = attempted_at
            selected_attempt_start = attempt_start
            break

        if selected_target is None or selected_stream_iter is None or first_chunk is None:
            if quota_reservation is not None and organization_id:
                await UsageQuotaService.release_concurrency_slot(
                    settings=settings,
                    organization_id=organization_id,
                    request_id=req_id,
                )
            await self._rate_limiter.release_tokens_on_failure(
                settings=settings,
                reservation=gateway_reservation,
                release_rpm=False,
            )
            if last_error is None and saw_open_circuit:
                last_error = ProviderUnavailableError(
                    "All eligible providers currently have open circuit breakers."
                )
            assert last_error is not None
            await self._persist_execution_record(
                settings=settings,
                request_id=req_id,
                correlation_id=corr_id,
                api_key_id=api_key_id,
                organization_id=organization_id,
                user_id=user_id,
                requested_model=model,
                selected_provider=None,
                provider_request_id=None,
                status="failed",
                http_status_code=last_error.status_code,
                requested_at=requested_at,
                completed_at=datetime.now(timezone.utc),
                total_duration_ms=round((time.perf_counter() - total_start) * 1000, 2),
                input_tokens=None,
                output_tokens=None,
                total_tokens=None,
                usage_reported=False,
                actual_cost_usd=None,
                error_category=last_error.error_code,
                sanitized_error_message=redact_sensitive_text(last_error.message),
                retry_count=max(0, len(attempts) - 1),
                fallback_triggered=fallback_triggered,
                fallback_from_provider=fallback_from_provider if fallback_triggered else None,
                is_streaming=True,
                attempts=attempts,
            )
            await self._commit_or_release_org_usage(
                settings=settings,
                quota_reservation=quota_reservation,
                organization_id=organization_id,
                req_id=req_id,
                api_key_id=api_key_id,
                user_id=user_id,
                provider=attempts[-1].provider_slug if attempts else None,
                model=model,
                request_status="failed",
                execution_outcome="failed",
                input_tokens=None,
                output_tokens=None,
                total_tokens=None,
                usage_reported=False,
                requested_at=requested_at,
                entered_upstream=bool(attempts),
            )
            raise last_error

        async def _sse_generator() -> AsyncIterator[str]:
            slug = selected_target.candidate.slug
            created_ts = int(time.time())
            prompt_tok: int | None = first_chunk.prompt_tokens
            completion_tok: int | None = first_chunk.completion_tokens
            total_tok: int | None = first_chunk.total_tokens
            usage_reported = first_chunk.usage_reported
            provider_req_id: str | None = first_chunk.provider_request_id
            actual_cost: float | None = first_chunk.actual_cost_usd
            stream_rate_limits = first_chunk.rate_limits
            final_status = "succeeded"
            final_http = 200
            err_code: str | None = None
            err_msg: str | None = None
            stream_persisted = False

            async def _finalize_and_persist(
                *,
                status_val: str,
                http_val: int,
                err_code_val: str | None,
                err_msg_val: str | None,
            ) -> None:
                nonlocal stream_persisted
                if stream_persisted:
                    return
                stream_persisted = True
                completed_at = datetime.now(timezone.utc)
                attempts.append(
                    AttemptInsertData(
                        provider_id=selected_target.provider_id,
                        provider_slug=slug,
                        model_id=selected_target_model,
                        attempt_sequence=selected_seq,
                        attempted_at=selected_attempted_at,
                        completed_at=completed_at,
                        duration_ms=round(
                            (time.perf_counter() - selected_attempt_start) * 1000, 2
                        ),
                        status="succeeded" if status_val == "succeeded" else "failed",
                        http_status_code=http_val,
                        failure_category=err_code_val,
                        sanitized_failure_reason=err_msg_val,
                        fallback_triggered=(
                            selected_seq > 1
                            or fallback_from_provider is not None
                            or selected_target_model != model
                        ),
                        succeeded=(status_val == "succeeded"),
                        provider_request_id=provider_req_id,
                    )
                )
                await self._persist_execution_record(
                    settings=settings,
                    request_id=req_id,
                    correlation_id=corr_id,
                    api_key_id=api_key_id,
                    organization_id=organization_id,
                    user_id=user_id,
                    requested_model=model,
                    selected_provider=slug if status_val == "succeeded" else None,
                    provider_request_id=provider_req_id,
                    status=status_val,
                    http_status_code=http_val,
                    requested_at=requested_at,
                    completed_at=completed_at,
                    total_duration_ms=round(
                        (time.perf_counter() - total_start) * 1000, 2
                    ),
                    input_tokens=prompt_tok,
                    output_tokens=completion_tok,
                    total_tokens=total_tok,
                    usage_reported=usage_reported,
                    actual_cost_usd=actual_cost,
                    error_category=err_code_val,
                    sanitized_error_message=err_msg_val,
                    retry_count=max(0, selected_seq - 1),
                    fallback_triggered=fallback_triggered,
                    fallback_from_provider=(
                        fallback_from_provider if fallback_triggered else None
                    ),
                    is_streaming=True,
                    attempts=attempts,
                )
                await self._commit_or_release_org_usage(
                    settings=settings,
                    quota_reservation=quota_reservation,
                    organization_id=organization_id,
                    req_id=req_id,
                    api_key_id=api_key_id,
                    user_id=user_id,
                    provider=slug if status_val == "succeeded" else (attempts[-1].provider_slug if attempts else None),
                    model=selected_target_model or model,
                    request_status=status_val,
                    execution_outcome=status_val,
                    input_tokens=prompt_tok,
                    output_tokens=completion_tok,
                    total_tokens=total_tok,
                    usage_reported=usage_reported,
                    requested_at=requested_at,
                    entered_upstream=True,
                )

            def _format_sse(chunk: StreamChunk) -> str:
                delta: dict[str, object] = {}
                if chunk.content:
                    delta["content"] = chunk.content
                payload = {
                    "id": f"chatcmpl_{req_id}",
                    "object": "chat.completion.chunk",
                    "created": created_ts,
                    "model": selected_target_model,
                    "provider": slug,
                    "request_id": req_id,
                    "correlation_id": corr_id,
                    "choices": [
                        {
                            "index": 0,
                            "delta": delta,
                            "finish_reason": chunk.finish_reason,
                        }
                    ],
                }
                if chunk.usage_reported:
                    payload["usage"] = {
                        "usage_reported": True,
                        "prompt_tokens": chunk.prompt_tokens,
                        "completion_tokens": chunk.completion_tokens,
                        "total_tokens": chunk.total_tokens,
                        "estimated_cost_usd": chunk.actual_cost_usd,
                    }
                return f"data: {json.dumps(payload)}\n\n"

            try:
                yield _format_sse(first_chunk)

                async for chunk in selected_stream_iter:
                    if chunk.provider_request_id:
                        provider_req_id = chunk.provider_request_id
                    if chunk.actual_cost_usd is not None:
                        actual_cost = chunk.actual_cost_usd
                    if chunk.rate_limits is not None:
                        stream_rate_limits = chunk.rate_limits
                    if chunk.usage_reported:
                        usage_reported = True
                        prompt_tok = chunk.prompt_tokens
                        completion_tok = chunk.completion_tokens
                        total_tok = chunk.total_tokens
                    yield _format_sse(chunk)

                # Record reliability, reconcile tokens, and persist BEFORE sending [DONE]
                # so clients closing immediately on [DONE] cannot cancel persistence.
                await circuit_breaker.record_success(slug)
                await self._rate_limiter.reconcile_tokens(
                    settings=settings,
                    reservation=gateway_reservation,
                    actual_total_tokens=total_tok,
                    usage_reported=usage_reported,
                )
                if selected_prov_res is not None:
                    await self._rate_limiter.reconcile_tokens(
                        settings=settings,
                        reservation=selected_prov_res,
                        actual_total_tokens=total_tok,
                        usage_reported=usage_reported,
                    )
                rl = stream_rate_limits
                mark_exhausted = bool(rl and rl.remaining_requests == 0)
                reset_after = (
                    rl.reset_requests_seconds or (float(rl.retry_after_seconds) if rl.retry_after_seconds else None)
                    if rl
                    else None
                )
                await self._record_provider_quota_event(
                    settings=settings,
                    provider_slug=slug,
                    provider_id=selected_target.provider_id,
                    increment_request=True,
                    prompt_tokens=prompt_tok,
                    completion_tokens=completion_tok,
                    actual_cost_usd=actual_cost,
                    mark_exhausted=mark_exhausted,
                    reset_after_seconds=reset_after,
                )
                await _finalize_and_persist(
                    status_val="succeeded",
                    http_val=200,
                    err_code_val=None,
                    err_msg_val=None,
                )
                yield "data: [DONE]\n\n"
            except asyncio.CancelledError:
                if not stream_persisted:
                    final_status = "cancelled"
                    final_http = 499
                    err_code = "client_disconnected"
                    err_msg = "Client disconnected during streaming inference."
                raise
            except GatewayException as exc:
                final_status = "failed"
                final_http = exc.status_code
                err_code = exc.error_code
                err_msg = redact_sensitive_text(exc.message)
                if is_circuit_tripping_error(exc):
                    await circuit_breaker.record_failure(slug, reason=exc.error_code)
                await _finalize_and_persist(
                    status_val=final_status,
                    http_val=final_http,
                    err_code_val=err_code,
                    err_msg_val=err_msg,
                )
                err_payload = {
                    "error": {
                        "code": exc.error_code,
                        "message": err_msg,
                        "request_id": req_id,
                        "correlation_id": corr_id,
                    }
                }
                yield f"data: {json.dumps(err_payload)}\n\n"
                yield "data: [DONE]\n\n"
            finally:
                with_close = getattr(selected_stream_iter, "aclose", None)
                if callable(with_close):
                    try:
                        await asyncio.shield(with_close())
                    except BaseException:
                        pass
                if not stream_persisted:
                    try:
                        await asyncio.shield(
                            _finalize_and_persist(
                                status_val=final_status,
                                http_val=final_http,
                                err_code_val=err_code,
                                err_msg_val=err_msg,
                            )
                        )
                    except BaseException:
                        pass
                if quota_reservation is not None and organization_id:
                    try:
                        await asyncio.shield(
                            UsageQuotaService.release_concurrency_slot(
                                settings=settings,
                                organization_id=organization_id,
                                request_id=req_id,
                            )
                        )
                    except BaseException:
                        pass
                logger.info(
                    "Stream finished provider=%s model=%s subject=%s status=%s usage_reported=%s",
                    slug,
                    model,
                    subject,
                    final_status,
                    usage_reported,
                )

        return _sse_generator()
