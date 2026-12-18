"""Observability endpoints: requests, provider attempts, failover history, and usage."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.api.dependencies.auth import AuthContextDep
from app.api.dependencies.common import SettingsDep
from app.core.exceptions import GatewayException, RequestNotFoundError
from app.db.session import get_session_factory
from app.models.observability import GatewayRequest, ProviderAttempt
from app.repositories.observability_repository import (
    ObservabilityRepository,
    RequestFilterParams,
)
from app.schemas.errors import GatewayErrorResponseSchema
from app.schemas.observability import (
    GatewayRequestDetailSchema,
    GatewayRequestSummarySchema,
    PaginatedObservabilityResponse,
    ProviderAttemptSchema,
    ProviderAttemptsResponse,
    RequestDetailResponse,
    UsageAggregationSchema,
    UsageBreakdownItemSchema,
    UsageResponse,
)

router = APIRouter(tags=["Observability & Usage"])


def _map_attempt(a: ProviderAttempt) -> ProviderAttemptSchema:
    return ProviderAttemptSchema(
        id=a.id,
        request_id=a.request_id,
        provider_id=a.provider_id,
        provider_slug=a.provider_slug,
        model_id=a.model_id,
        attempt_sequence=a.attempt_sequence,
        attempted_at=a.attempted_at,
        completed_at=a.completed_at,
        duration_ms=a.duration_ms,
        status=a.status,
        http_status_code=a.http_status_code,
        failure_category=a.failure_category,
        sanitized_failure_reason=a.sanitized_failure_reason,
        fallback_triggered=a.fallback_triggered,
        succeeded=a.succeeded,
        provider_request_id=a.provider_request_id,
    )


def _map_request_summary(r: GatewayRequest) -> GatewayRequestSummarySchema:
    return GatewayRequestSummarySchema(
        id=r.id,
        request_id=r.request_id,
        correlation_id=r.correlation_id,
        api_key_id=r.api_key_id,
        requested_model=r.requested_model,
        selected_provider=r.selected_provider,
        provider_request_id=r.provider_request_id,
        status=r.status,
        http_status_code=r.http_status_code,
        requested_at=r.requested_at,
        completed_at=r.completed_at,
        total_duration_ms=r.total_duration_ms,
        input_tokens=r.input_tokens,
        output_tokens=r.output_tokens,
        total_tokens=r.total_tokens,
        usage_reported=r.usage_reported,
        actual_cost_usd=r.actual_cost_usd,
        error_category=r.error_category,
        sanitized_error_message=r.sanitized_error_message,
        retry_count=r.retry_count,
        fallback_triggered=r.fallback_triggered,
        fallback_from_provider=r.fallback_from_provider,
        is_streaming=r.is_streaming,
    )


def _validate_date_range(date_from: datetime | None, date_to: datetime | None) -> None:
    if date_from and date_to and date_from > date_to:
        raise GatewayException(
            message="date_from must be earlier than or equal to date_to.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            error_code="validation_error",
        )


def _empty_usage() -> UsageAggregationSchema:
    return UsageAggregationSchema(
        total_requests=0,
        successful_requests=0,
        failed_requests=0,
        requests_with_reported_usage=0,
        requests_without_reported_usage=0,
        total_input_tokens=None,
        total_output_tokens=None,
        total_tokens=None,
        total_reported_cost_usd=None,
        avg_duration_ms=None,
        by_provider=[],
        by_model=[],
        daily=[],
        monthly=[],
    )


@router.get(
    "/requests",
    response_model=PaginatedObservabilityResponse[GatewayRequestSummarySchema],
    summary="List persisted gateway requests",
    responses={
        401: {"model": GatewayErrorResponseSchema},
        422: {"model": GatewayErrorResponseSchema},
    },
)
async def list_requests(
    settings: SettingsDep,
    auth: AuthContextDep,
    provider: Annotated[str | None, Query(max_length=64)] = None,
    model: Annotated[str | None, Query(max_length=160)] = None,
    request_status: Annotated[str | None, Query(alias="status", max_length=24)] = None,
    date_from: Annotated[datetime | None, Query()] = None,
    date_to: Annotated[datetime | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PaginatedObservabilityResponse[GatewayRequestSummarySchema]:
    """Return paginated sanitized gateway request logs with filters."""
    _validate_date_range(date_from, date_to)

    session_factory = get_session_factory()
    if session_factory is None or not settings.database_url:
        return PaginatedObservabilityResponse(
            database_connected=False,
            data_source="unavailable",
            detail="PostgreSQL is not configured. Configure DATABASE_URL and run Alembic migrations.",
            total=0,
            limit=limit,
            offset=offset,
            items=[],
        )

    if auth.auth_mode == "saas_user_session" and auth.organization_id is None:
        return PaginatedObservabilityResponse(
            database_connected=True,
            data_source="persisted",
            total=0,
            limit=limit,
            offset=offset,
            items=[],
        )

    filters = RequestFilterParams(
        provider=provider,
        model=model,
        status=request_status,
        date_from=date_from,
        date_to=date_to,
        organization_id=auth.organization_id,
    )
    try:
        async with session_factory() as session:
            repo = ObservabilityRepository(session)
            rows, total = await repo.list_requests(
                filters=filters, limit=limit, offset=offset
            )
    except Exception as exc:
        return PaginatedObservabilityResponse(
            database_connected=False,
            data_source="unavailable",
            detail=f"Database query unavailable ({type(exc).__name__}).",
            total=0,
            limit=limit,
            offset=offset,
            items=[],
        )

    return PaginatedObservabilityResponse(
        database_connected=True,
        data_source="persisted",
        total=total,
        limit=limit,
        offset=offset,
        items=[_map_request_summary(row) for row in rows],
    )


@router.get(
    "/requests/{request_id}",
    response_model=RequestDetailResponse,
    summary="Get gateway request details and provider attempts",
    responses={
        401: {"model": GatewayErrorResponseSchema},
        404: {"model": GatewayErrorResponseSchema},
        503: {"model": GatewayErrorResponseSchema},
    },
)
async def get_request_detail(
    request_id: str,
    settings: SettingsDep,
    auth: AuthContextDep,
) -> RequestDetailResponse:
    """Return complete sanitized request metadata and chronological attempts."""
    session_factory = get_session_factory()
    if session_factory is None or not settings.database_url:
        raise GatewayException(
            message="Database is not configured; request details are unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            error_code="database_unavailable",
        )

    if auth.auth_mode == "saas_user_session" and auth.organization_id is None:
        raise RequestNotFoundError(request_id)

    try:
        async with session_factory() as session:
            repo = ObservabilityRepository(session)
            record = await repo.get_request_by_request_id(
                request_id, organization_id=auth.organization_id
            )
    except Exception as exc:
        raise GatewayException(
            message=f"Database query unavailable ({type(exc).__name__}).",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            error_code="database_unavailable",
        ) from exc

    if record is None:
        raise RequestNotFoundError(request_id)

    summary = _map_request_summary(record)
    detail_item = GatewayRequestDetailSchema(
        **summary.model_dump(),
        attempts=[_map_attempt(a) for a in record.attempts],
    )
    return RequestDetailResponse(
        database_connected=True,
        data_source="persisted",
        item=detail_item,
    )


@router.get(
    "/requests/{request_id}/attempts",
    response_model=ProviderAttemptsResponse,
    summary="List chronological provider attempts for a request",
    responses={
        401: {"model": GatewayErrorResponseSchema},
        404: {"model": GatewayErrorResponseSchema},
        503: {"model": GatewayErrorResponseSchema},
    },
)
async def list_request_attempts(
    request_id: str,
    settings: SettingsDep,
    auth: AuthContextDep,
) -> ProviderAttemptsResponse:
    """Return ordered provider execution history for a specific request ID."""
    session_factory = get_session_factory()
    if session_factory is None or not settings.database_url:
        raise GatewayException(
            message="Database is not configured; provider attempts are unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            error_code="database_unavailable",
        )

    if auth.auth_mode == "saas_user_session" and auth.organization_id is None:
        raise RequestNotFoundError(request_id)

    try:
        async with session_factory() as session:
            repo = ObservabilityRepository(session)
            record = await repo.get_request_by_request_id(
                request_id, organization_id=auth.organization_id
            )
            if record is None:
                raise RequestNotFoundError(request_id)
            attempts = await repo.list_attempts_for_request(
                request_id, organization_id=auth.organization_id
            )
    except GatewayException:
        raise
    except Exception as exc:
        raise GatewayException(
            message=f"Database query unavailable ({type(exc).__name__}).",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            error_code="database_unavailable",
        ) from exc

    return ProviderAttemptsResponse(
        database_connected=True,
        data_source="persisted",
        request_id=request_id,
        items=[_map_attempt(a) for a in attempts],
    )


@router.get(
    "/failovers",
    response_model=PaginatedObservabilityResponse[ProviderAttemptSchema],
    summary="List genuine provider failures and failover attempts",
    responses={401: {"model": GatewayErrorResponseSchema}},
)
async def list_failover_history(
    settings: SettingsDep,
    auth: AuthContextDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PaginatedObservabilityResponse[ProviderAttemptSchema]:
    """Return persisted provider attempts involving failures, retries, or fallbacks."""
    session_factory = get_session_factory()
    if session_factory is None or not settings.database_url:
        return PaginatedObservabilityResponse(
            database_connected=False,
            data_source="unavailable",
            detail="PostgreSQL is not configured. Failover history is unavailable.",
            total=0,
            limit=limit,
            offset=offset,
            items=[],
        )

    if auth.auth_mode == "saas_user_session" and auth.organization_id is None:
        return PaginatedObservabilityResponse(
            database_connected=True,
            data_source="persisted",
            total=0,
            limit=limit,
            offset=offset,
            items=[],
        )

    try:
        async with session_factory() as session:
            repo = ObservabilityRepository(session)
            rows, total = await repo.list_failover_attempts(
                limit=limit, offset=offset, organization_id=auth.organization_id
            )
    except Exception as exc:
        return PaginatedObservabilityResponse(
            database_connected=False,
            data_source="unavailable",
            detail=f"Database query unavailable ({type(exc).__name__}).",
            total=0,
            limit=limit,
            offset=offset,
            items=[],
        )

    return PaginatedObservabilityResponse(
        database_connected=True,
        data_source="persisted",
        total=total,
        limit=limit,
        offset=offset,
        items=[_map_attempt(a) for a in rows],
    )


@router.get(
    "/usage",
    response_model=UsageResponse,
    summary="Get aggregated gateway usage metrics",
    responses={
        401: {"model": GatewayErrorResponseSchema},
        422: {"model": GatewayErrorResponseSchema},
    },
)
async def get_usage_metrics(
    settings: SettingsDep,
    auth: AuthContextDep,
    provider: Annotated[str | None, Query(max_length=64)] = None,
    date_from: Annotated[datetime | None, Query()] = None,
    date_to: Annotated[datetime | None, Query()] = None,
) -> UsageResponse:
    """Aggregate usage strictly from persisted GatewayRequest records."""
    _validate_date_range(date_from, date_to)

    session_factory = get_session_factory()
    if session_factory is None or not settings.database_url:
        return UsageResponse(
            database_connected=False,
            data_source="unavailable",
            detail="PostgreSQL is not configured. Usage analytics are unavailable.",
            usage=_empty_usage(),
        )

    if auth.auth_mode == "saas_user_session" and auth.organization_id is None:
        return UsageResponse(
            database_connected=True,
            data_source="persisted",
            usage=_empty_usage(),
        )

    filters = RequestFilterParams(
        provider=provider,
        date_from=date_from,
        date_to=date_to,
        organization_id=auth.organization_id,
    )
    try:
        async with session_factory() as session:
            repo = ObservabilityRepository(session)
            raw = await repo.get_usage_summary(filters=filters)
    except Exception as exc:
        return UsageResponse(
            database_connected=False,
            data_source="unavailable",
            detail=f"Database query unavailable ({type(exc).__name__}).",
            usage=_empty_usage(),
        )

    return UsageResponse(
        database_connected=True,
        data_source="persisted",
        usage=UsageAggregationSchema(
            total_requests=int(raw["total_requests"]),  # type: ignore[arg-type]
            successful_requests=int(raw["successful_requests"]),  # type: ignore[arg-type]
            failed_requests=int(raw["failed_requests"]),  # type: ignore[arg-type]
            requests_with_reported_usage=int(raw["requests_with_reported_usage"]),  # type: ignore[arg-type]
            requests_without_reported_usage=int(raw["requests_without_reported_usage"]),  # type: ignore[arg-type]
            total_input_tokens=raw["total_input_tokens"],  # type: ignore[arg-type]
            total_output_tokens=raw["total_output_tokens"],  # type: ignore[arg-type]
            total_tokens=raw["total_tokens"],  # type: ignore[arg-type]
            total_reported_cost_usd=raw["total_reported_cost_usd"],  # type: ignore[arg-type]
            avg_duration_ms=raw.get("avg_duration_ms"),  # type: ignore[arg-type]
            by_provider=[
                UsageBreakdownItemSchema(**item)  # type: ignore[arg-type]
                for item in raw["by_provider"]  # type: ignore[attr-defined]
            ],
            by_model=[
                UsageBreakdownItemSchema(**item)  # type: ignore[arg-type]
                for item in raw["by_model"]  # type: ignore[attr-defined]
            ],
            daily=[
                UsageBreakdownItemSchema(**item)  # type: ignore[arg-type]
                for item in raw["daily"]  # type: ignore[attr-defined]
            ],
            monthly=[
                UsageBreakdownItemSchema(**item)  # type: ignore[arg-type]
                for item in raw["monthly"]  # type: ignore[attr-defined]
            ],
        ),
    )
