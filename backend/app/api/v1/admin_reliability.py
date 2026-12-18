"""Authenticated administrative endpoints for rate limits and circuit breakers."""

import logging

from fastapi import APIRouter

from app.api.dependencies.auth import PlatformOrDevAdminDep
from app.api.dependencies.common import SettingsDep
from app.core.exceptions import DependencyUnavailableError
from app.core.logging import request_id_ctx
from app.db.redis import probe_redis
from app.db.session import get_session_factory
from app.models.audit import AdminAuditLog
from app.providers.registry import build_provider_registry
from app.reliability.circuit_breaker import CircuitBreakerStatus, RedisCircuitBreaker
from app.reliability.rate_limiter import DistributedRateLimiter, RateLimitScopeSpec
from app.repositories.registry_repository import RegistryRepository
from app.schemas.errors import GatewayErrorResponseSchema
from app.schemas.reliability import (
    CircuitBreakerDetailResponse,
    CircuitBreakerItemSchema,
    CircuitBreakerResetResponse,
    CircuitBreakersListResponse,
    RateLimitScopeStatusSchema,
    RateLimitsOverviewResponse,
)

logger = logging.getLogger("gateway.admin.reliability")

router = APIRouter(prefix="/admin", tags=["Reliability & Rate Limits"])


async def _known_provider_specs(
    settings: SettingsDep,
) -> list[tuple[str, int, int]]:
    """Return known (provider_slug, rpm_limit, tpm_limit) from DB or static registry."""
    specs: dict[str, tuple[str, int, int]] = {}
    for entry in build_provider_registry(settings):
        specs[entry.metadata.name] = (
            entry.metadata.name,
            settings.rate_limit_default_provider_rpm,
            settings.rate_limit_default_provider_tpm,
        )

    session_factory = get_session_factory()
    if session_factory is not None and settings.database_url:
        try:
            async with session_factory() as session:
                repo = RegistryRepository(session)
                for p in await repo.list_providers():
                    specs[p.slug] = (
                        p.slug,
                        p.rpm_limit or settings.rate_limit_default_provider_rpm,
                        p.tpm_limit or settings.rate_limit_default_provider_tpm,
                    )
        except Exception:
            pass

    return list(specs.values())


def _map_cb_item(
    provider_id: str,
    status_obj: CircuitBreakerStatus | None,
    settings: SettingsDep,
) -> CircuitBreakerItemSchema:
    if status_obj is None:
        return CircuitBreakerItemSchema(
            provider_id=provider_id,
            state="unavailable",
            failure_count=None,
            success_count=None,
            half_open_in_flight=None,
            failure_threshold=settings.circuit_breaker_failure_threshold,
            recovery_timeout_seconds=settings.circuit_breaker_recovery_timeout_seconds,
        )
    return CircuitBreakerItemSchema(
        provider_id=status_obj.provider_slug,
        state=status_obj.state.value,
        failure_count=status_obj.failure_count,
        success_count=status_obj.success_count,
        half_open_in_flight=status_obj.half_open_in_flight,
        failure_threshold=settings.circuit_breaker_failure_threshold,
        recovery_timeout_seconds=settings.circuit_breaker_recovery_timeout_seconds,
        opened_at=status_obj.opened_at,
        recovery_at=status_obj.recovery_at,
        last_failure_at=status_obj.last_failure_at,
        last_success_at=status_obj.last_success_at,
        last_failure_reason=status_obj.last_failure_reason,
        last_reset_at=status_obj.last_reset_at,
        last_reset_by=status_obj.last_reset_by,
    )


@router.get(
    "/rate-limits",
    response_model=RateLimitsOverviewResponse,
    summary="Inspect configured RPM/TPM limits and live Redis usage",
    responses={401: {"model": GatewayErrorResponseSchema}},
)
async def get_rate_limits_overview(
    settings: SettingsDep,
    auth: PlatformOrDevAdminDep,
) -> RateLimitsOverviewResponse:
    """Return configured rate limits and actual Redis counter snapshots when connected."""
    redis_ok, redis_err = await probe_redis(settings)
    limiter = DistributedRateLimiter()

    scope_defs: list[tuple[str, RateLimitScopeSpec]] = [
        (
            "global",
            RateLimitScopeSpec(
                scope_name="global",
                rpm_limit=settings.rate_limit_global_rpm,
                tpm_limit=settings.rate_limit_global_tpm,
            ),
        ),
        (
            "api_key",
            RateLimitScopeSpec(
                scope_name=f"key:{auth.api_key_id or 'anonymous'}",
                rpm_limit=settings.rate_limit_default_key_rpm,
                tpm_limit=settings.rate_limit_default_key_tpm,
            ),
        ),
    ]

    for slug, rpm_lim, tpm_lim in await _known_provider_specs(settings):
        scope_defs.append(
            (
                "provider",
                RateLimitScopeSpec(
                    scope_name=f"provider:{slug}",
                    rpm_limit=rpm_lim,
                    tpm_limit=tpm_lim,
                ),
            )
        )

    scopes: list[RateLimitScopeStatusSchema] = []
    for scope_type, spec in scope_defs:
        snap = (
            await limiter.get_scope_usage(settings=settings, spec=spec)
            if redis_ok
            else None
        )
        scopes.append(
            RateLimitScopeStatusSchema(
                scope=spec.scope_name,
                scope_type=scope_type,
                rpm_limit=spec.rpm_limit,
                rpm_used=snap.rpm_used if snap else None,
                rpm_remaining=snap.rpm_remaining if snap else None,
                tpm_limit=spec.tpm_limit,
                tpm_used=snap.tpm_used if snap else None,
                tpm_remaining=snap.tpm_remaining if snap else None,
                window_reset_seconds=snap.window_reset_seconds if snap else None,
            )
        )

    return RateLimitsOverviewResponse(
        redis_connected=redis_ok,
        rate_limit_enabled=settings.rate_limit_enabled,
        window_seconds=settings.rate_limit_window_seconds,
        detail=(
            None
            if redis_ok
            else f"Redis unavailable ({redis_err or 'not configured'}); live counters not active."
        ),
        scopes=scopes,
    )


@router.get(
    "/circuit-breakers",
    response_model=CircuitBreakersListResponse,
    summary="List distributed provider circuit-breaker states",
    responses={401: {"model": GatewayErrorResponseSchema}},
)
async def list_circuit_breakers(
    settings: SettingsDep,
    _auth: PlatformOrDevAdminDep,
) -> CircuitBreakersListResponse:
    """Return live Redis circuit-breaker state for supported/registered providers."""
    redis_ok, redis_err = await probe_redis(settings)
    cb = RedisCircuitBreaker(settings=settings)
    providers = await _known_provider_specs(settings)

    items: list[CircuitBreakerItemSchema] = []
    for slug, _rpm, _tpm in providers:
        status_obj = await cb.get_status(slug) if redis_ok else None
        items.append(_map_cb_item(slug, status_obj, settings))

    return CircuitBreakersListResponse(
        redis_connected=redis_ok,
        circuit_breaker_enabled=settings.circuit_breaker_enabled,
        detail=(
            None
            if redis_ok
            else f"Redis unavailable ({redis_err or 'not configured'}); circuit breaker state unavailable."
        ),
        items=items,
    )


@router.get(
    "/circuit-breakers/{provider_id}",
    response_model=CircuitBreakerDetailResponse,
    summary="Inspect circuit-breaker state for a specific provider",
    responses={401: {"model": GatewayErrorResponseSchema}},
)
async def get_provider_circuit_breaker(
    provider_id: str,
    settings: SettingsDep,
    _auth: PlatformOrDevAdminDep,
) -> CircuitBreakerDetailResponse:
    """Return observed Redis circuit-breaker state for provider_id."""
    redis_ok, _ = await probe_redis(settings)
    cb = RedisCircuitBreaker(settings=settings)
    status_obj = await cb.get_status(provider_id) if redis_ok else None

    return CircuitBreakerDetailResponse(
        redis_connected=redis_ok,
        circuit_breaker_enabled=settings.circuit_breaker_enabled,
        item=_map_cb_item(provider_id, status_obj, settings),
    )


@router.post(
    "/circuit-breakers/{provider_id}/reset",
    response_model=CircuitBreakerResetResponse,
    summary="Administratively reset a provider circuit breaker",
    responses={
        401: {"model": GatewayErrorResponseSchema},
        403: {"model": GatewayErrorResponseSchema},
        503: {"model": GatewayErrorResponseSchema},
    },
)
async def reset_provider_circuit_breaker(
    provider_id: str,
    settings: SettingsDep,
    admin_auth: PlatformOrDevAdminDep,
) -> CircuitBreakerResetResponse:
    """Reset a provider circuit breaker in Redis and write an audit log entry."""
    redis_ok, redis_err = await probe_redis(settings)
    if not redis_ok:
        raise DependencyUnavailableError(
            f"Redis is unavailable ({redis_err or 'not configured'}); cannot reset circuit breaker."
        )

    actor = admin_auth.api_key_id or admin_auth.subject
    cb = RedisCircuitBreaker(settings=settings)
    updated_status = await cb.reset(provider_id, reset_by=actor)

    audit_persisted = False
    audit_id: str | None = None
    session_factory = get_session_factory()
    if session_factory is not None and settings.database_url:
        try:
            async with session_factory() as session:
                async with session.begin():
                    audit = AdminAuditLog(
                        action="circuit_breaker_reset",
                        target_type="provider_circuit_breaker",
                        target_id=provider_id,
                        actor_subject=admin_auth.subject,
                        actor_key_id=admin_auth.api_key_id,
                        request_id=request_id_ctx.get(),
                        detail=f"Circuit breaker manually reset to closed for provider '{provider_id}'.",
                    )
                    session.add(audit)
                    await session.flush()
                    audit_id = audit.id
                    audit_persisted = True
        except Exception as exc:
            logger.warning(
                "Failed to persist admin audit record (%s); Redis reset succeeded.",
                type(exc).__name__,
            )

    logger.info(
        "Admin circuit breaker reset provider=%s actor=%s audit_persisted=%s",
        provider_id,
        actor,
        audit_persisted,
    )

    return CircuitBreakerResetResponse(
        reset=True,
        audit_persisted=audit_persisted,
        audit_id=audit_id,
        item=_map_cb_item(provider_id, updated_status, settings),
    )
