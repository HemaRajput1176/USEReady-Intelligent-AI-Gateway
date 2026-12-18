"""Async SQLAlchemy 2.0 repository for request persistence, attempts, and usage."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.observability import GatewayRequest, ProviderAttempt


@dataclass(frozen=True)
class AttemptInsertData:
    """Data required to persist a single provider execution attempt."""

    provider_id: str | None
    provider_slug: str
    model_id: str
    attempt_sequence: int
    attempted_at: datetime
    completed_at: datetime | None
    duration_ms: float | None
    status: str
    http_status_code: int | None
    failure_category: str | None
    sanitized_failure_reason: str | None
    fallback_triggered: bool
    succeeded: bool
    provider_request_id: str | None = None


@dataclass(frozen=True)
class RequestFilterParams:
    """Query filters for request history and usage aggregation."""

    provider: str | None = None
    model: str | None = None
    status: str | None = None
    date_from: datetime | None = None
    date_to: datetime | None = None
    organization_id: str | None = None


@dataclass
class _Accumulator:
    total_requests: int = 0
    successful_requests: int = 0
    failed_requests: int = 0
    with_usage: int = 0
    without_usage: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cost_count: int = 0
    reported_cost_usd: float = 0.0
    duration_count: int = 0
    duration_sum_ms: float = 0.0

    def add(
        self,
        *,
        status: str,
        usage_reported: bool,
        input_tokens: int | None,
        output_tokens: int | None,
        total_tokens: int | None,
        actual_cost_usd: float | None,
        duration_ms: float | None = None,
    ) -> None:
        self.total_requests += 1
        if status == "succeeded":
            self.successful_requests += 1
        else:
            self.failed_requests += 1

        if usage_reported:
            self.with_usage += 1
            if input_tokens is not None:
                self.input_tokens += input_tokens
            if output_tokens is not None:
                self.output_tokens += output_tokens
            if total_tokens is not None:
                self.total_tokens += total_tokens
        else:
            self.without_usage += 1

        if actual_cost_usd is not None:
            self.cost_count += 1
            self.reported_cost_usd += actual_cost_usd

        if duration_ms is not None:
            self.duration_count += 1
            self.duration_sum_ms += duration_ms

    def to_dict(self, key: str | None = None) -> dict[str, object]:
        payload: dict[str, object] = {
            "total_requests": self.total_requests,
            "successful_requests": self.successful_requests,
            "failed_requests": self.failed_requests,
            "requests_with_reported_usage": self.with_usage,
            "requests_without_reported_usage": self.without_usage,
            "input_tokens": self.input_tokens if self.with_usage > 0 else None,
            "output_tokens": self.output_tokens if self.with_usage > 0 else None,
            "total_tokens": self.total_tokens if self.with_usage > 0 else None,
            "reported_cost_usd": (
                round(self.reported_cost_usd, 6) if self.cost_count > 0 else None
            ),
            "avg_duration_ms": (
                round(self.duration_sum_ms / self.duration_count, 2)
                if self.duration_count > 0
                else None
            ),
        }
        if key is not None:
            payload["key"] = key
        return payload


def _normalize_dt(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class ObservabilityRepository:
    """Data-access layer for gateway requests, provider attempts, and usage summaries."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_request_with_attempts(
        self,
        *,
        request_id: str,
        correlation_id: str,
        api_key_id: str | None,
        requested_model: str,
        selected_provider: str | None,
        status: str,
        http_status_code: int,
        requested_at: datetime,
        completed_at: datetime | None,
        total_duration_ms: float | None,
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
        provider_request_id: str | None = None,
        organization_id: str | None = None,
        user_id: str | None = None,
    ) -> GatewayRequest:
        """Persist a GatewayRequest and all ProviderAttempt rows within the active session."""
        req_record = GatewayRequest(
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
        )
        self.session.add(req_record)
        await self.session.flush()

        for attempt in attempts:
            self.session.add(
                ProviderAttempt(
                    gateway_request_id=req_record.id,
                    request_id=request_id,
                    provider_id=attempt.provider_id,
                    provider_slug=attempt.provider_slug,
                    model_id=attempt.model_id,
                    attempt_sequence=attempt.attempt_sequence,
                    attempted_at=attempt.attempted_at,
                    completed_at=attempt.completed_at,
                    duration_ms=attempt.duration_ms,
                    status=attempt.status,
                    http_status_code=attempt.http_status_code,
                    failure_category=attempt.failure_category,
                    sanitized_failure_reason=attempt.sanitized_failure_reason,
                    fallback_triggered=attempt.fallback_triggered,
                    succeeded=attempt.succeeded,
                    provider_request_id=attempt.provider_request_id,
                )
            )
        await self.session.flush()
        return req_record

    @staticmethod
    def _build_request_conditions(filters: RequestFilterParams) -> list[object]:
        conditions: list[object] = []
        if filters.provider:
            conditions.append(GatewayRequest.selected_provider == filters.provider)
        if filters.model:
            conditions.append(GatewayRequest.requested_model == filters.model)
        if filters.status:
            conditions.append(GatewayRequest.status == filters.status)
        if filters.date_from:
            conditions.append(GatewayRequest.requested_at >= filters.date_from)
        if filters.date_to:
            conditions.append(GatewayRequest.requested_at <= filters.date_to)
        if filters.organization_id is not None:
            conditions.append(GatewayRequest.organization_id == filters.organization_id)
        return conditions

    async def list_requests(
        self,
        *,
        filters: RequestFilterParams,
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[GatewayRequest], int]:
        """Return paginated gateway requests matching filters and total count."""
        conditions = self._build_request_conditions(filters)
        where_clause = and_(*conditions) if conditions else None

        count_stmt = select(func.count(GatewayRequest.id))
        data_stmt = (
            select(GatewayRequest)
            .order_by(GatewayRequest.requested_at.desc())
            .limit(limit)
            .offset(offset)
        )
        if where_clause is not None:
            count_stmt = count_stmt.where(where_clause)
            data_stmt = data_stmt.where(where_clause)

        total = int((await self.session.execute(count_stmt)).scalar_one())
        rows = list((await self.session.execute(data_stmt)).scalars().all())
        return rows, total

    async def get_request_by_request_id(
        self, request_id: str, *, organization_id: str | None = None
    ) -> GatewayRequest | None:
        """Fetch a single GatewayRequest with ordered ProviderAttempt records."""
        stmt = (
            select(GatewayRequest)
            .options(selectinload(GatewayRequest.attempts))
            .where(GatewayRequest.request_id == request_id)
        )
        if organization_id is not None:
            stmt = stmt.where(GatewayRequest.organization_id == organization_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_attempts_for_request(
        self, request_id: str, *, organization_id: str | None = None
    ) -> list[ProviderAttempt]:
        """Return chronological provider attempts for a request ID."""
        stmt = (
            select(ProviderAttempt)
            .where(ProviderAttempt.request_id == request_id)
            .order_by(ProviderAttempt.attempt_sequence.asc())
        )
        if organization_id is not None:
            stmt = stmt.join(
                GatewayRequest, ProviderAttempt.gateway_request_id == GatewayRequest.id
            ).where(GatewayRequest.organization_id == organization_id)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_failover_attempts(
        self,
        *,
        limit: int = 25,
        offset: int = 0,
        organization_id: str | None = None,
    ) -> tuple[list[ProviderAttempt], int]:
        """Return genuine attempts involved in retries, failures, or fallbacks."""
        condition = or_(
            ProviderAttempt.fallback_triggered.is_(True),
            ProviderAttempt.attempt_sequence > 1,
            ProviderAttempt.succeeded.is_(False),
        )
        count_stmt = select(func.count(ProviderAttempt.id)).where(condition)
        data_stmt = (
            select(ProviderAttempt)
            .where(condition)
            .order_by(ProviderAttempt.attempted_at.desc(), ProviderAttempt.attempt_sequence.desc())
            .limit(limit)
            .offset(offset)
        )
        if organization_id is not None:
            count_stmt = count_stmt.join(
                GatewayRequest, ProviderAttempt.gateway_request_id == GatewayRequest.id
            ).where(GatewayRequest.organization_id == organization_id)
            data_stmt = data_stmt.join(
                GatewayRequest, ProviderAttempt.gateway_request_id == GatewayRequest.id
            ).where(GatewayRequest.organization_id == organization_id)
        total = int((await self.session.execute(count_stmt)).scalar_one())
        rows = list((await self.session.execute(data_stmt)).scalars().all())
        return rows, total

    async def get_usage_summary(
        self, *, filters: RequestFilterParams
    ) -> dict[str, object]:
        """Aggregate usage metrics strictly from persisted GatewayRequest records."""
        conditions = self._build_request_conditions(filters)
        stmt = select(
            GatewayRequest.selected_provider,
            GatewayRequest.requested_model,
            GatewayRequest.status,
            GatewayRequest.usage_reported,
            GatewayRequest.input_tokens,
            GatewayRequest.output_tokens,
            GatewayRequest.total_tokens,
            GatewayRequest.actual_cost_usd,
            GatewayRequest.total_duration_ms,
            GatewayRequest.requested_at,
        )
        if conditions:
            stmt = stmt.where(and_(*conditions))

        rows = (await self.session.execute(stmt)).all()

        overall = _Accumulator()
        by_provider: dict[str, _Accumulator] = defaultdict(_Accumulator)
        by_model: dict[str, _Accumulator] = defaultdict(_Accumulator)
        by_day: dict[str, _Accumulator] = defaultdict(_Accumulator)
        by_month: dict[str, _Accumulator] = defaultdict(_Accumulator)

        for (
            provider_slug,
            model_id,
            req_status,
            usage_reported,
            in_tok,
            out_tok,
            tot_tok,
            cost_usd,
            dur_ms,
            req_at,
        ) in rows:
            provider_key = provider_slug or "unselected"
            dt_utc = _normalize_dt(req_at)
            day_key = dt_utc.strftime("%Y-%m-%d")
            month_key = dt_utc.strftime("%Y-%m")

            kwargs = dict(
                status=req_status,
                usage_reported=usage_reported,
                input_tokens=in_tok,
                output_tokens=out_tok,
                total_tokens=tot_tok,
                actual_cost_usd=cost_usd,
                duration_ms=dur_ms,
            )
            overall.add(**kwargs)
            by_provider[provider_key].add(**kwargs)
            by_model[model_id].add(**kwargs)
            by_day[day_key].add(**kwargs)
            by_month[month_key].add(**kwargs)

        return {
            "total_requests": overall.total_requests,
            "successful_requests": overall.successful_requests,
            "failed_requests": overall.failed_requests,
            "requests_with_reported_usage": overall.with_usage,
            "requests_without_reported_usage": overall.without_usage,
            "total_input_tokens": overall.input_tokens if overall.with_usage > 0 else None,
            "total_output_tokens": overall.output_tokens if overall.with_usage > 0 else None,
            "total_tokens": overall.total_tokens if overall.with_usage > 0 else None,
            "total_reported_cost_usd": (
                round(overall.reported_cost_usd, 6) if overall.cost_count > 0 else None
            ),
            "avg_duration_ms": (
                round(overall.duration_sum_ms / overall.duration_count, 2)
                if overall.duration_count > 0
                else None
            ),
            "by_provider": [
                by_provider[k].to_dict(key=k) for k in sorted(by_provider.keys())
            ],
            "by_model": [by_model[k].to_dict(key=k) for k in sorted(by_model.keys())],
            "daily": [by_day[k].to_dict(key=k) for k in sorted(by_day.keys())],
            "monthly": [by_month[k].to_dict(key=k) for k in sorted(by_month.keys())],
        }
