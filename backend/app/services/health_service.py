"""Health check orchestration service."""

from datetime import datetime, timezone

from app.core.config import Settings
from app.db.redis import probe_redis
from app.db.session import probe_database
from app.providers.base import ProviderConfigStatus
from app.providers.registry import build_provider_registry
from app.schemas.health import (
    DependenciesSummarySchema,
    DependencyStatusSchema,
    HealthResponseSchema,
    OperationsSummarySchema,
    PolicySummarySchema,
    ReadinessResponseSchema,
)


async def get_gateway_health(settings: Settings) -> HealthResponseSchema:
    """Build gateway health payload with optional live dependency probes."""
    pg_configured = bool(settings.database_url)
    redis_configured = bool(settings.redis_url)

    if settings.check_dependencies_on_health and pg_configured:
        pg_ok, pg_err = await probe_database(settings)
        pg_status = DependencyStatusSchema(
            configured=True,
            status="connected" if pg_ok else "unreachable",
            detail=None if pg_ok else pg_err,
        )
    else:
        pg_status = DependencyStatusSchema(
            configured=pg_configured,
            status="not_configured",
            detail="Probe disabled in Phase 1 standalone mode"
            if pg_configured
            else "DATABASE_URL not configured",
        )

    if settings.check_dependencies_on_health and redis_configured:
        redis_ok, redis_err = await probe_redis(settings)
        redis_status = DependencyStatusSchema(
            configured=True,
            status="connected" if redis_ok else "unreachable",
            detail=None if redis_ok else redis_err,
        )
    else:
        redis_status = DependencyStatusSchema(
            configured=redis_configured,
            status="not_configured",
            detail="Probe disabled in Phase 1 standalone mode"
            if redis_configured
            else "REDIS_URL not configured",
        )

    overall_status = "healthy"
    if settings.check_dependencies_on_health and (
        pg_status.status == "unreachable" or redis_status.status == "unreachable"
    ):
        overall_status = "degraded"

    providers = build_provider_registry(settings)
    configured_count = sum(
        1 for p in providers if p.config_status == ProviderConfigStatus.CONFIGURED
    )

    return HealthResponseSchema(
        status=overall_status,
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        phase=settings.phase,
        timestamp=datetime.now(timezone.utc).isoformat(),
        dependencies=DependenciesSummarySchema(
            postgresql=pg_status,
            redis=redis_status,
        ),
        policy=PolicySummarySchema(
            zero_paid_api_policy=settings.zero_paid_api_policy,
            allow_paid_providers=settings.allow_paid_providers,
            monthly_spend_cap_usd=settings.max_monthly_spend_usd,
            configured_providers=configured_count,
            total_supported_providers=len(providers),
        ),
    )


async def get_gateway_readiness(settings: Settings) -> tuple[bool, ReadinessResponseSchema]:
    """Evaluate strict runtime readiness (PostgreSQL & required Redis must connect without exposing secrets)."""
    pg_configured = bool(settings.database_url)
    redis_configured = bool(settings.redis_url)

    if pg_configured:
        pg_ok, pg_err = await probe_database(settings)
        pg_status = DependencyStatusSchema(
            configured=True,
            status="connected" if pg_ok else "unreachable",
            detail=None if pg_ok else pg_err,
        )
    else:
        pg_status = DependencyStatusSchema(
            configured=False,
            status="not_configured",
            detail="DATABASE_URL not configured",
        )

    if redis_configured:
        redis_ok, redis_err = await probe_redis(settings)
        redis_status = DependencyStatusSchema(
            configured=True,
            status="connected" if redis_ok else "unreachable",
            detail=None if redis_ok else redis_err,
        )
    else:
        redis_status = DependencyStatusSchema(
            configured=False,
            status="not_configured",
            detail="REDIS_URL not configured",
        )

    db_ready = (not pg_configured) or (pg_status.status == "connected")
    if settings.redis_required:
        redis_ready = redis_configured and (redis_status.status == "connected")
    else:
        redis_ready = (not redis_configured) or (redis_status.status == "connected")

    is_ready = db_ready and redis_ready
    providers = build_provider_registry(settings)
    configured_count = sum(
        1 for p in providers if p.config_status == ProviderConfigStatus.CONFIGURED
    )

    payload = ReadinessResponseSchema(
        ready=is_ready,
        status="ready" if is_ready else "degraded",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        timestamp=datetime.now(timezone.utc).isoformat(),
        dependencies=DependenciesSummarySchema(
            postgresql=pg_status,
            redis=redis_status,
        ),
        policy=PolicySummarySchema(
            zero_paid_api_policy=settings.zero_paid_api_policy,
            allow_paid_providers=settings.allow_paid_providers,
            monthly_spend_cap_usd=settings.max_monthly_spend_usd,
            configured_providers=configured_count,
            total_supported_providers=len(providers),
        ),
        operations=OperationsSummarySchema(
            require_auth=settings.require_auth,
            billing_mode=settings.billing_mode,
            live_payments_enabled=settings.billing_live_payments_enabled,
            email_enabled=settings.email_enabled,
            discovery_enabled=settings.discovery_enabled,
            ollama_enabled=settings.ollama_enabled,
            groq_enabled=settings.groq_enabled,
            gemini_enabled=settings.gemini_enabled,
        ),
    )
    return is_ready, payload
