"""Centralized SaaS Entitlement Engine with fail-closed enforcement and cache invalidation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import time

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import GatewayException
from app.models.saas import (
    OrganizationRecord,
    OrganizationSubscriptionRecord,
    SaasPlanRecord,
)
from app.services.usage_quota_service import utc_month_bounds

logger = logging.getLogger("gateway.entitlements")


def _utcnow(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


@dataclass(frozen=True)
class EffectiveEntitlements:
    """Immutable snapshot of resolved organization plan entitlements and active status."""

    organization_id: str
    organization_status: str
    subscription_id: str
    subscription_status: str
    billing_mode: str
    current_period_start: datetime
    current_period_end: datetime
    effective_at: datetime
    grace_period_end: datetime | None
    canceled_at: datetime | None
    plan_id: str
    plan_slug: str
    plan_name: str
    plan_version: int
    plan_is_active: bool
    monthly_request_quota: int | None
    monthly_token_quota: int | None
    rpm_limit: int
    tpm_limit: int
    max_members: int | None
    max_api_keys: int | None
    max_provider_configs: int | None
    max_workspaces: int | None
    max_concurrent_requests: int
    log_retention_days: int
    analytics_retention_days: int
    support_level: str
    allowed_strategies: tuple[str, ...]
    allowed_providers: tuple[str, ...]
    allowed_models: tuple[str, ...]
    feature_flags: dict[str, bool]


class EntitlementEngine:
    """Authoritative fail-closed entitlement evaluator with explicit TTL cache invalidation."""

    _cache: dict[str, tuple[float, EffectiveEntitlements]] = {}
    _ttl_seconds: float = 15.0

    @classmethod
    def invalidate(cls, organization_id: str) -> None:
        cls._cache.pop(organization_id, None)

    @classmethod
    def invalidate_all(cls) -> None:
        cls._cache.clear()

    @classmethod
    async def bump_redis_invalidation(
        cls, redis_client: Redis | None, organization_id: str
    ) -> None:
        cls.invalidate(organization_id)
        if redis_client is None:
            return
        try:
            await redis_client.incr(f"gw:entitlement:ver:{organization_id}")
        except (RedisError, TimeoutError, OSError):
            return

    @classmethod
    async def resolve_effective_entitlements(
        cls,
        session: AsyncSession,
        organization_id: str,
        *,
        use_cache: bool = True,
        now: datetime | None = None,
    ) -> EffectiveEntitlements:
        """Load org + subscription + plan from PostgreSQL and enforce active status strictly."""
        current = _utcnow(now)
        if use_cache and now is None:
            cached = cls._cache.get(organization_id)
            if cached is not None and cached[0] > time.monotonic():
                return cached[1]

        org = (
            await session.execute(
                select(OrganizationRecord).where(OrganizationRecord.id == organization_id)
            )
        ).scalar_one_or_none()
        if org is None:
            raise GatewayException(
                "Authenticated organization was not found.",
                status_code=404,
                error_code="organization_not_found",
            )
        if org.status != "active":
            raise GatewayException(
                f"Organization '{org.name}' is currently '{org.status}'.",
                status_code=403,
                error_code="organization_suspended",
            )

        row = (
            await session.execute(
                select(OrganizationSubscriptionRecord, SaasPlanRecord)
                .join(
                    SaasPlanRecord,
                    SaasPlanRecord.id == OrganizationSubscriptionRecord.plan_id,
                )
                .where(OrganizationSubscriptionRecord.organization_id == organization_id)
            )
        ).first()
        if row is None:
            raise GatewayException(
                "No active subscription plan is configured for this organization.",
                status_code=403,
                error_code="subscription_inactive",
            )

        sub_rec, plan = row
        if not plan.is_active:
            raise GatewayException(
                f"Assigned plan '{plan.name}' is inactive.",
                status_code=403,
                error_code="plan_inactive",
            )

        period_end = _utcnow(sub_rec.current_period_end)
        grace_end = _utcnow(sub_rec.grace_period_end) if sub_rec.grace_period_end else None

        if sub_rec.status in ("canceled", "expired", "suspended"):
            raise GatewayException(
                f"Organization subscription is '{sub_rec.status}'.",
                status_code=403,
                error_code=f"subscription_{sub_rec.status}",
            )

        if sub_rec.status == "past_due":
            if grace_end is None or grace_end < current:
                raise GatewayException(
                    "Organization subscription is past due and outside any configured grace period.",
                    status_code=403,
                    error_code="subscription_inactive",
                )
        elif sub_rec.status not in ("active", "trialing"):
            raise GatewayException(
                f"Organization subscription status '{sub_rec.status}' does not permit access.",
                status_code=403,
                error_code="subscription_inactive",
            )

        if period_end < current and (grace_end is None or grace_end < current):
            raise GatewayException(
                "Organization subscription period has expired.",
                status_code=403,
                error_code="subscription_expired",
            )

        _, month_start, month_end = utc_month_bounds(current)
        ent = EffectiveEntitlements(
            organization_id=org.id,
            organization_status=org.status,
            subscription_id=sub_rec.id,
            subscription_status=sub_rec.status,
            billing_mode=sub_rec.billing_mode,
            current_period_start=month_start,
            current_period_end=month_end,
            effective_at=_utcnow(getattr(sub_rec, "effective_at", None) or sub_rec.created_at),
            grace_period_end=grace_end,
            canceled_at=_utcnow(sub_rec.canceled_at) if sub_rec.canceled_at else None,
            plan_id=plan.id,
            plan_slug=plan.slug,
            plan_name=plan.name,
            plan_version=int(getattr(plan, "plan_version", 1) or 1),
            plan_is_active=bool(getattr(plan, "is_active", True)),
            monthly_request_quota=plan.monthly_request_quota,
            monthly_token_quota=plan.monthly_token_quota,
            rpm_limit=int(plan.rpm_limit),
            tpm_limit=int(plan.tpm_limit),
            max_members=plan.max_members,
            max_api_keys=plan.max_api_keys,
            max_provider_configs=plan.max_provider_configs,
            max_workspaces=getattr(plan, "max_workspaces", 1),
            max_concurrent_requests=int(getattr(plan, "max_concurrent_requests", 2) or 2),
            log_retention_days=int(plan.log_retention_days),
            analytics_retention_days=int(plan.analytics_retention_days),
            support_level=plan.support_level,
            allowed_strategies=tuple(str(s) for s in (plan.allowed_strategies or [])),
            allowed_providers=tuple(str(p).lower() for p in (getattr(plan, "allowed_providers", None) or [])),
            allowed_models=tuple(str(m) for m in (getattr(plan, "allowed_models", None) or [])),
            feature_flags={
                str(k): bool(v)
                for k, v in (getattr(plan, "feature_flags", None) or {}).items()
            },
        )
        if now is None:
            cls._cache[organization_id] = (time.monotonic() + cls._ttl_seconds, ent)
        return ent

    @staticmethod
    def assert_feature_enabled(ent: EffectiveEntitlements, feature: str) -> None:
        """Verify feature entitlement strictly (explicit boolean flag)."""
        if ent.feature_flags and not ent.feature_flags.get(feature, False):
            raise GatewayException(
                f"Feature '{feature}' is not included in the '{ent.plan_name}' plan.",
                status_code=403,
                error_code="feature_not_included",
            )

    @staticmethod
    def assert_model_and_provider_allowed(
        ent: EffectiveEntitlements,
        *,
        provider_slug: str | None = None,
        model_id: str | None = None,
    ) -> None:
        """Check plan-level provider/model restrictions when configured on the plan."""
        if provider_slug and ent.allowed_providers:
            if provider_slug.strip().lower() not in ent.allowed_providers:
                raise GatewayException(
                    f"Provider '{provider_slug}' is not included in the '{ent.plan_name}' plan.",
                    status_code=403,
                    error_code="feature_not_included",
                )
        if model_id and ent.allowed_models:
            if model_id not in ent.allowed_models:
                raise GatewayException(
                    f"Model '{model_id}' is not included in the '{ent.plan_name}' plan.",
                    status_code=403,
                    error_code="feature_not_included",
                )
