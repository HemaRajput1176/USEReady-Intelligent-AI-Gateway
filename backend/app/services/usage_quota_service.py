"""Authoritative PostgreSQL usage accounting, monthly quota reservations, Redis concurrency, and reconciliation."""

from __future__ import annotations

import asyncio
import calendar
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import (
    DependencyUnavailableError,
    QuotaExhaustedError,
    RateLimitExhaustedError,
)
from app.db.redis import ensure_redis_ready
from app.models.observability import GatewayRequest
from app.models.saas import (
    OrganizationUsageLedgerRecord,
    OrganizationUsagePeriodRecord,
    SaasPlanRecord,
)
from app.reliability.rate_limiter import current_window_bucket

logger = logging.getLogger("gateway.usage_quota")

_ACQUIRE_CONCURRENCY_LUA = """
local key = KEYS[1]
local member = ARGV[1]
local limit = tonumber(ARGV[2])
local now_ms = tonumber(ARGV[3])
local expiry_ms = tonumber(ARGV[4])
local ttl_sec = tonumber(ARGV[5])

redis.call("ZREMRANGEBYSCORE", key, "-inf", now_ms)
local cur = redis.call("ZCARD", key)
if limit > 0 and cur >= limit then
  return {0, cur}
end
redis.call("ZADD", key, expiry_ms, member)
redis.call("EXPIRE", key, ttl_sec)
return {1, cur + 1}
"""

_RELEASE_CONCURRENCY_LUA = """
local key = KEYS[1]
local member = ARGV[1]
redis.call("ZREM", key, member)
return redis.call("ZCARD", key)
"""


def _utcnow(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def utc_month_bounds(now: datetime | None = None) -> tuple[str, datetime, datetime]:
    """Return exact UTC (period_key 'YYYY-MM', period_start, period_end) across leap years & year boundaries."""
    dt = _utcnow(now)
    start = datetime(dt.year, dt.month, 1, 0, 0, 0, tzinfo=timezone.utc)
    _, days_in_month = calendar.monthrange(dt.year, dt.month)
    if dt.month == 12:
        end = datetime(dt.year + 1, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    else:
        end = datetime(dt.year, dt.month + 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    _ = days_in_month
    return dt.strftime("%Y-%m"), start, end


@dataclass(frozen=True)
class QuotaAdmissionReservation:
    """Tracks an active PostgreSQL quota reservation and Redis concurrency slot."""

    organization_id: str
    period_key: str
    period_start: datetime
    period_end: datetime
    reserved_tokens: int
    concurrency_slot_id: str
    concurrency_backend: str  # redis | postgres


class UsageQuotaService:
    """Transactional quota reservation, idempotent usage ledger accounting, and Redis reconciliation."""

    _org_locks: dict[str, asyncio.Lock] = {}

    @classmethod
    def _org_lock(cls, organization_id: str) -> asyncio.Lock:
        lock = cls._org_locks.get(organization_id)
        if lock is None:
            lock = asyncio.Lock()
            cls._org_locks[organization_id] = lock
        return lock

    @staticmethod
    async def ensure_usage_period(
        session: AsyncSession,
        organization_id: str,
        *,
        now: datetime | None = None,
        for_update: bool = False,
    ) -> OrganizationUsagePeriodRecord:
        period_key, period_start, period_end = utc_month_bounds(now)
        stmt = select(OrganizationUsagePeriodRecord).where(
            OrganizationUsagePeriodRecord.organization_id == organization_id,
            OrganizationUsagePeriodRecord.period_key == period_key,
        )
        if for_update:
            stmt = stmt.with_for_update()
        rec = (await session.execute(stmt)).scalar_one_or_none()
        if rec is not None:
            return rec

        try:
            async with session.begin_nested():
                rec = OrganizationUsagePeriodRecord(
                    organization_id=organization_id,
                    period_key=period_key,
                    period_start=period_start,
                    period_end=period_end,
                    requests_used=0,
                    requests_reserved=0,
                    input_tokens=0,
                    output_tokens=0,
                    total_tokens=0,
                    tokens_reserved=0,
                    unavailable_token_requests=0,
                    in_flight_requests=0,
                )
                session.add(rec)
                await session.flush()
        except IntegrityError:
            pass

        stmt = select(OrganizationUsagePeriodRecord).where(
            OrganizationUsagePeriodRecord.organization_id == organization_id,
            OrganizationUsagePeriodRecord.period_key == period_key,
        )
        if for_update:
            stmt = stmt.with_for_update()
        return (await session.execute(stmt)).scalar_one()

    @staticmethod
    async def reserve_execution_quota(
        session: AsyncSession,
        *,
        organization_id: str,
        plan: SaasPlanRecord,
        estimated_tokens: int,
        request_id: str,
        now: datetime | None = None,
    ) -> QuotaAdmissionReservation:
        """Atomically verify and reserve monthly request + token quota inside PostgreSQL."""
        current = _utcnow(now)
        period = await UsageQuotaService.ensure_usage_period(
            session, organization_id, now=current, for_update=True
        )
        period_end_utc = _utcnow(period.period_end)
        retry_after = max(1, int((period_end_utc - current).total_seconds()))
        reset_iso = period_end_utc.isoformat()

        est_reserve = max(0, estimated_tokens) if plan.monthly_token_quota is not None else 0
        conds = [
            OrganizationUsagePeriodRecord.id == period.id,
        ]
        if plan.monthly_request_quota is not None:
            conds.append(
                (OrganizationUsagePeriodRecord.requests_used + OrganizationUsagePeriodRecord.requests_reserved)
                < plan.monthly_request_quota
            )
        if plan.monthly_token_quota is not None:
            conds.append(
                (
                    OrganizationUsagePeriodRecord.total_tokens
                    + OrganizationUsagePeriodRecord.tokens_reserved
                    + est_reserve
                )
                <= plan.monthly_token_quota
            )

        upd_res = await session.execute(
            update(OrganizationUsagePeriodRecord)
            .where(and_(*conds))
            .values(
                requests_reserved=OrganizationUsagePeriodRecord.requests_reserved + 1,
                tokens_reserved=OrganizationUsagePeriodRecord.tokens_reserved + est_reserve,
                in_flight_requests=OrganizationUsagePeriodRecord.in_flight_requests + 1,
            )
        )
        await session.flush()

        if (upd_res.rowcount or 0) == 0:
            await session.refresh(period)
            effective_requests = int(period.requests_used) + int(period.requests_reserved)
            if (
                plan.monthly_request_quota is not None
                and effective_requests >= plan.monthly_request_quota
            ):
                raise QuotaExhaustedError(
                    f"Organization monthly request quota ({plan.monthly_request_quota}) exhausted on plan '{plan.name}'.",
                    retry_after_seconds=retry_after,
                    quota_context={
                        "limit_type": "monthly_request_quota",
                        "current_usage": effective_requests,
                        "limit": plan.monthly_request_quota,
                        "remaining": max(0, plan.monthly_request_quota - effective_requests),
                        "reset_at": reset_iso,
                    },
                )
            effective_tokens = int(period.total_tokens) + int(period.tokens_reserved)
            raise QuotaExhaustedError(
                f"Organization monthly token quota ({plan.monthly_token_quota}) exhausted on plan '{plan.name}'.",
                retry_after_seconds=retry_after,
                quota_context={
                    "limit_type": "monthly_token_quota",
                    "current_usage": int(period.total_tokens),
                    "limit": plan.monthly_token_quota,
                    "remaining": max(
                        0, (plan.monthly_token_quota or 0) - effective_tokens
                    ),
                    "reset_at": reset_iso,
                },
            )

        return QuotaAdmissionReservation(
            organization_id=organization_id,
            period_key=period.period_key,
            period_start=_utcnow(period.period_start),
            period_end=period_end_utc,
            reserved_tokens=est_reserve,
            concurrency_slot_id=request_id,
            concurrency_backend="postgres",
        )

    @staticmethod
    async def release_reserved_quota(
        session: AsyncSession,
        *,
        organization_id: str,
        period_key: str,
        reserved_tokens: int,
    ) -> None:
        """Roll back reserved monthly counters when a request is rejected before provider dispatch."""
        stmt = (
            select(OrganizationUsagePeriodRecord)
            .where(
                OrganizationUsagePeriodRecord.organization_id == organization_id,
                OrganizationUsagePeriodRecord.period_key == period_key,
            )
            .with_for_update()
        )
        period = (await session.execute(stmt)).scalar_one_or_none()
        if period is None:
            return
        period.requests_reserved = max(0, int(period.requests_reserved) - 1)
        period.tokens_reserved = max(0, int(period.tokens_reserved) - max(0, reserved_tokens))
        period.in_flight_requests = max(0, int(period.in_flight_requests) - 1)
        await session.flush()

    @staticmethod
    async def acquire_concurrency_slot(
        *,
        settings: Settings,
        session: AsyncSession,
        organization_id: str,
        request_id: str,
        max_concurrent_requests: int,
        period_key: str,
        redis_client: Redis | None = None,
    ) -> str:
        """Acquire atomic per-organization concurrency slot via Redis Lua with PostgreSQL fallback."""
        client = redis_client or await ensure_redis_ready(settings)
        limit = max(1, int(max_concurrent_requests))
        if client is not None:
            ttl_sec = max(60, int(settings.provider_execution_timeout_seconds * 3))
            now_ms = int(_utcnow().timestamp() * 1000)
            expiry_ms = now_ms + (ttl_sec * 1000)
            conc_key = f"gw:conc:org:{organization_id}"
            try:
                res = await client.eval(
                    _ACQUIRE_CONCURRENCY_LUA,
                    1,
                    conc_key,
                    request_id,
                    str(limit),
                    str(now_ms),
                    str(expiry_ms),
                    str(ttl_sec),
                )
                allowed = int(res[0]) == 1
                current = int(res[1])
                if not allowed:
                    raise RateLimitExhaustedError(
                        f"Organization concurrent request limit ({limit}) reached.",
                        retry_after_seconds=2,
                        quota_context={
                            "limit_type": "concurrent_requests",
                            "current_usage": current,
                            "limit": limit,
                            "remaining": 0,
                        },
                    )
                return "redis"
            except RateLimitExhaustedError:
                raise
            except (RedisError, TimeoutError, OSError) as exc:
                if settings.redis_required:
                    raise DependencyUnavailableError(
                        "Distributed concurrency limiter unavailable due to Redis error."
                    ) from exc

        # PostgreSQL authoritative fallback (remember reserve_execution_quota already incremented in_flight_requests by 1)
        stmt = select(OrganizationUsagePeriodRecord.in_flight_requests).where(
            OrganizationUsagePeriodRecord.organization_id == organization_id,
            OrganizationUsagePeriodRecord.period_key == period_key,
        )
        in_flight = int((await session.execute(stmt)).scalar_one_or_none() or 0)
        if in_flight > limit:
            raise RateLimitExhaustedError(
                f"Organization concurrent request limit ({limit}) reached.",
                retry_after_seconds=2,
                quota_context={
                    "limit_type": "concurrent_requests",
                    "current_usage": in_flight - 1,
                    "limit": limit,
                    "remaining": 0,
                },
            )
        return "postgres"

    @staticmethod
    async def release_concurrency_slot(
        *,
        settings: Settings,
        organization_id: str,
        request_id: str,
        redis_client: Redis | None = None,
    ) -> None:
        client = redis_client or await ensure_redis_ready(settings)
        if client is None:
            return
        try:
            await client.eval(
                _RELEASE_CONCURRENCY_LUA,
                1,
                f"gw:conc:org:{organization_id}",
                request_id,
            )
        except (RedisError, TimeoutError, OSError):
            return

    @staticmethod
    async def commit_request_usage(
        session: AsyncSession,
        *,
        organization_id: str,
        request_id: str,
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
        reserved_tokens: int = 0,
        period_key: str | None = None,
        request_timestamp: datetime | None = None,
        counted_against_quota: bool = True,
    ) -> OrganizationUsageLedgerRecord:
        """Idempotently record logical request usage and update authoritative PostgreSQL period totals."""
        existing = (
            await session.execute(
                select(OrganizationUsageLedgerRecord).where(
                    OrganizationUsageLedgerRecord.request_id == request_id
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing

        ts = _utcnow(request_timestamp)
        resolved_period_key, _, _ = utc_month_bounds(ts)
        target_period_key = period_key or resolved_period_key

        period = await UsageQuotaService.ensure_usage_period(
            session, organization_id, now=ts, for_update=True
        )

        # Never invent token usage; keep NULL when upstream omits usage
        in_tok = input_tokens if usage_reported and input_tokens is not None else None
        out_tok = output_tokens if usage_reported and output_tokens is not None else None
        tot_tok = total_tokens if usage_reported and total_tokens is not None else None
        has_tokens = bool(usage_reported and tot_tok is not None)

        ledger = OrganizationUsageLedgerRecord(
            organization_id=organization_id,
            api_key_id=api_key_id,
            user_id=user_id,
            request_id=request_id,
            period_key=target_period_key,
            provider=provider,
            model=model,
            request_status=request_status,
            execution_outcome=execution_outcome,
            input_tokens=in_tok,
            output_tokens=out_tok,
            total_tokens=tot_tok,
            usage_reported=has_tokens,
            counted_against_quota=counted_against_quota,
            request_timestamp=ts,
        )
        session.add(ledger)

        if counted_against_quota:
            period.requests_used = int(period.requests_used) + 1
        period.requests_reserved = max(0, int(period.requests_reserved) - 1)
        period.tokens_reserved = max(0, int(period.tokens_reserved) - max(0, reserved_tokens))
        period.in_flight_requests = max(0, int(period.in_flight_requests) - 1)

        if has_tokens:
            period.input_tokens = int(period.input_tokens) + int(in_tok or 0)
            period.output_tokens = int(period.output_tokens) + int(out_tok or 0)
            period.total_tokens = int(period.total_tokens) + int(tot_tok or 0)
        elif counted_against_quota:
            period.unavailable_token_requests = int(period.unavailable_token_requests) + 1

        await session.flush()
        return ledger

    @staticmethod
    async def reconcile_organization_usage(
        session: AsyncSession,
        *,
        settings: Settings,
        organization_id: str,
        now: datetime | None = None,
        clear_stale_reservations: bool = True,
        redis_client: Redis | None = None,
    ) -> dict[str, object]:
        """Recompute authoritative PostgreSQL monthly counters from the ledger and sync Redis."""
        current = _utcnow(now)
        period_key, period_start, period_end = utc_month_bounds(current)
        period = await UsageQuotaService.ensure_usage_period(
            session, organization_id, now=current, for_update=True
        )

        # Backfill any GatewayRequest rows in this UTC month that were persisted before ledger existed
        existing_req_ids = set(
            (
                await session.execute(
                    select(OrganizationUsageLedgerRecord.request_id).where(
                        OrganizationUsageLedgerRecord.organization_id == organization_id,
                        OrganizationUsageLedgerRecord.period_key == period_key,
                    )
                )
            )
            .scalars()
            .all()
        )
        gw_rows = (
            await session.execute(
                select(GatewayRequest).where(
                    GatewayRequest.organization_id == organization_id,
                    GatewayRequest.requested_at >= period_start,
                    GatewayRequest.requested_at < period_end,
                    GatewayRequest.selected_provider.is_not(None),
                )
            )
        ).scalars().all()
        for gw in gw_rows:
            if gw.request_id in existing_req_ids:
                continue
            session.add(
                OrganizationUsageLedgerRecord(
                    organization_id=organization_id,
                    api_key_id=gw.api_key_id,
                    user_id=gw.user_id,
                    request_id=gw.request_id,
                    period_key=period_key,
                    provider=gw.selected_provider,
                    model=gw.requested_model,
                    request_status=gw.status,
                    execution_outcome=gw.status,
                    input_tokens=gw.input_tokens if gw.usage_reported else None,
                    output_tokens=gw.output_tokens if gw.usage_reported else None,
                    total_tokens=gw.total_tokens if gw.usage_reported else None,
                    usage_reported=bool(gw.usage_reported and gw.total_tokens is not None),
                    counted_against_quota=True,
                    request_timestamp=_utcnow(gw.requested_at),
                )
            )
        await session.flush()

        agg = (
            await session.execute(
                select(
                    func.count(OrganizationUsageLedgerRecord.id),
                    func.coalesce(func.sum(OrganizationUsageLedgerRecord.input_tokens), 0),
                    func.coalesce(func.sum(OrganizationUsageLedgerRecord.output_tokens), 0),
                    func.coalesce(func.sum(OrganizationUsageLedgerRecord.total_tokens), 0),
                ).where(
                    OrganizationUsageLedgerRecord.organization_id == organization_id,
                    OrganizationUsageLedgerRecord.period_key == period_key,
                    OrganizationUsageLedgerRecord.counted_against_quota.is_(True),
                )
            )
        ).one()
        unavail_cnt = int(
            (
                await session.execute(
                    select(func.count(OrganizationUsageLedgerRecord.id)).where(
                        OrganizationUsageLedgerRecord.organization_id == organization_id,
                        OrganizationUsageLedgerRecord.period_key == period_key,
                        OrganizationUsageLedgerRecord.counted_against_quota.is_(True),
                        OrganizationUsageLedgerRecord.usage_reported.is_(False),
                    )
                )
            ).scalar_one()
        )

        cleared = 0
        if clear_stale_reservations:
            cleared = int(period.requests_reserved)
            period.requests_reserved = 0
            period.tokens_reserved = 0
            period.in_flight_requests = 0

        period.requests_used = int(agg[0] or 0)
        period.input_tokens = int(agg[1] or 0)
        period.output_tokens = int(agg[2] or 0)
        period.total_tokens = int(agg[3] or 0)
        period.unavailable_token_requests = unavail_cnt
        period.last_reconciled_at = current
        await session.flush()

        redis_synced = False
        client = redis_client or await ensure_redis_ready(settings)
        if client is not None:
            try:
                snap_key = f"gw:quota:org:{organization_id}:{period_key}"
                ttl_sec = max(60, int((period_end - current).total_seconds()))
                await client.set(
                    snap_key,
                    json.dumps(
                        {
                            "requests_used": period.requests_used,
                            "total_tokens": period.total_tokens,
                            "reconciled_at": current.isoformat(),
                        }
                    ),
                    ex=ttl_sec,
                )
                redis_synced = True
            except (RedisError, TimeoutError, OSError):
                redis_synced = False

        return {
            "organization_id": organization_id,
            "period_key": period_key,
            "requests_used": period.requests_used,
            "input_tokens": period.input_tokens,
            "output_tokens": period.output_tokens,
            "total_tokens": period.total_tokens,
            "unavailable_token_requests": period.unavailable_token_requests,
            "cleared_stale_reservations": cleared,
            "redis_synced": redis_synced,
            "reconciled_at": current,
        }

    @staticmethod
    async def read_redis_window_usage(
        *,
        settings: Settings,
        organization_id: str,
        redis_client: Redis | None = None,
    ) -> tuple[int, int]:
        """Read current Redis RPM and TPM counters for an organization cleanly without errors."""
        client = redis_client or await ensure_redis_ready(settings)
        if client is None:
            return 0, 0
        bucket_id, _ = current_window_bucket(settings.rate_limit_window_seconds)
        try:
            vals = await client.mget(
                f"gw:rl:org:{organization_id}:{bucket_id}:rpm",
                f"gw:rl:org:{organization_id}:{bucket_id}:tpm",
            )
            return int(vals[0] or 0), int(vals[1] or 0)
        except (RedisError, TimeoutError, OSError, ValueError):
            return 0, 0

    @staticmethod
    async def list_org_usage_history(
        session: AsyncSession,
        *,
        organization_id: str,
        period_key: str | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[OrganizationUsageLedgerRecord], int]:
        conds = [OrganizationUsageLedgerRecord.organization_id == organization_id]
        if period_key:
            conds.append(OrganizationUsageLedgerRecord.period_key == period_key)
        where_clause = and_(*conds)
        total = int(
            (
                await session.execute(
                    select(func.count(OrganizationUsageLedgerRecord.id)).where(where_clause)
                )
            ).scalar_one()
        )
        rows = list(
            (
                await session.execute(
                    select(OrganizationUsageLedgerRecord)
                    .where(where_clause)
                    .order_by(OrganizationUsageLedgerRecord.request_timestamp.desc())
                    .limit(limit)
                    .offset(offset)
                )
            )
            .scalars()
            .all()
        )
        return rows, total

    @staticmethod
    async def aggregate_org_period_breakdowns(
        session: AsyncSession,
        *,
        organization_id: str,
        period_key: str,
    ) -> dict[str, object]:
        rows = (
            await session.execute(
                select(OrganizationUsageLedgerRecord).where(
                    OrganizationUsageLedgerRecord.organization_id == organization_id,
                    OrganizationUsageLedgerRecord.period_key == period_key,
                )
            )
        ).scalars().all()

        def _blank() -> dict[str, int]:
            return {
                "requests": 0,
                "succeeded": 0,
                "failed": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "unavailable_token_requests": 0,
            }

        daily: dict[str, dict[str, int]] = defaultdict(_blank)
        by_provider: dict[str, dict[str, int]] = defaultdict(_blank)
        by_model: dict[str, dict[str, int]] = defaultdict(_blank)
        by_status: dict[str, dict[str, int]] = defaultdict(_blank)

        total_requests = 0
        successful_requests = 0
        failed_requests = 0
        unavailable_token_requests = 0
        reported_cnt = 0
        in_sum = 0
        out_sum = 0
        tot_sum = 0

        for r in rows:
            total_requests += 1
            is_ok = r.request_status == "succeeded"
            if is_ok:
                successful_requests += 1
            else:
                failed_requests += 1

            ts = _utcnow(r.request_timestamp)
            buckets = [
                daily[ts.strftime("%Y-%m-%d")],
                by_provider[r.provider or "unselected"],
                by_model[r.model],
                by_status[r.request_status],
            ]
            for b in buckets:
                b["requests"] += 1
                if is_ok:
                    b["succeeded"] += 1
                else:
                    b["failed"] += 1

            if r.usage_reported and r.total_tokens is not None:
                reported_cnt += 1
                ri = int(r.input_tokens or 0)
                ro = int(r.output_tokens or 0)
                rt = int(r.total_tokens or 0)
                in_sum += ri
                out_sum += ro
                tot_sum += rt
                for b in buckets:
                    b["input_tokens"] += ri
                    b["output_tokens"] += ro
                    b["total_tokens"] += rt
            else:
                unavailable_token_requests += 1
                for b in buckets:
                    b["unavailable_token_requests"] += 1

        def _fmt(mapping: dict[str, dict[str, int]]) -> list[dict[str, object]]:
            return [{"key": k, **mapping[k]} for k in sorted(mapping.keys())]

        return {
            "total_requests": total_requests,
            "successful_requests": successful_requests,
            "failed_requests": failed_requests,
            "unavailable_token_requests": unavailable_token_requests,
            "input_tokens": in_sum if reported_cnt > 0 else None,
            "output_tokens": out_sum if reported_cnt > 0 else None,
            "total_tokens": tot_sum if reported_cnt > 0 else None,
            "daily": _fmt(daily),
            "by_provider": _fmt(by_provider),
            "by_model": _fmt(by_model),
            "by_status": _fmt(by_status),
        }
