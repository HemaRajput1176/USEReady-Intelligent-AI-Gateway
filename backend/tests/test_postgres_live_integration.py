"""Live PostgreSQL 16 integration tests (executed only when LIVE_POSTGRES_URL is set)."""

from datetime import datetime, timedelta, timezone
import os
import uuid

import psycopg
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.db.session import dispose_db_engine, init_db_engine, probe_database
from app.models.observability import GatewayRequest
from app.models.registry import ModelRecord, ProviderRecord
from app.repositories.observability_repository import (
    AttemptInsertData,
    ObservabilityRepository,
    RequestFilterParams,
)

LIVE_POSTGRES_URL = os.getenv("LIVE_POSTGRES_URL")


def _sync_dsn(async_url: str) -> str:
    return (
        async_url.replace("postgresql+asyncpg://", "postgresql://")
        .replace("postgresql+psycopg://", "postgresql://")
    )


@pytest.mark.skipif(
    not LIVE_POSTGRES_URL,
    reason="LIVE_POSTGRES_URL not set; skipping live PostgreSQL integration tests.",
)
def test_live_postgres_sync_psycopg_connection() -> None:
    """Verify synchronous psycopg connection against real PostgreSQL."""
    assert LIVE_POSTGRES_URL is not None
    with psycopg.connect(_sync_dsn(LIVE_POSTGRES_URL), connect_timeout=5) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT current_database(), 1;")
            db_name, one = cur.fetchone()  # type: ignore[misc]
            assert db_name
            assert one == 1


@pytest.mark.skipif(
    not LIVE_POSTGRES_URL,
    reason="LIVE_POSTGRES_URL not set; skipping live PostgreSQL integration tests.",
)
async def test_live_postgres_async_probe_crud_fk_and_rollback() -> None:
    """Verify async engine, CRUD lifecycle, FK enforcement, and rollback on PostgreSQL."""
    assert LIVE_POSTGRES_URL is not None
    settings = Settings(database_url=LIVE_POSTGRES_URL)
    engine = init_db_engine(settings)
    assert engine is not None

    try:
        ok, err = await probe_database(settings)
        assert ok is True
        assert err is None

        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        suffix = uuid.uuid4().hex[:10]
        provider_slug = f"pg-live-{suffix}"
        rollback_slug = f"pg-live-rollback-{suffix}"

        # 1. INSERT + SELECT
        async with factory() as session:
            async with session.begin():
                provider = ProviderRecord(
                    slug=provider_slug,
                    display_name="PG Live Test Provider",
                    provider_type="local",
                    adapter_type="ollama",
                    protocol="ollama_rest",
                    base_url="http://localhost:11434",
                    auth_required=False,
                    free_tier_eligible=True,
                    requires_billing=False,
                    status="configured",
                    is_enabled=False,
                    adapter_validated=True,
                    discovery_source_type="manual",
                )
                session.add(provider)
                await session.flush()
                provider_id = provider.id
                session.add(
                    ModelRecord(
                        provider_id=provider_id,
                        model_id=f"test-model-{suffix}",
                        display_name="PG Live Model",
                        is_available=True,
                    )
                )

        # 2. SELECT + UPDATE
        async with factory() as session:
            async with session.begin():
                fetched = (
                    await session.execute(
                        select(ProviderRecord).where(ProviderRecord.slug == provider_slug)
                    )
                ).scalar_one()
                assert fetched.status == "configured"
                fetched.status = "verified"

        async with factory() as session:
            updated = (
                await session.execute(
                    select(ProviderRecord).where(ProviderRecord.slug == provider_slug)
                )
            ).scalar_one()
            assert updated.status == "verified"

        # 3. Transaction rollback must not persist partial writes
        with pytest.raises(RuntimeError, match="intentional-rollback"):
            async with factory() as session:
                async with session.begin():
                    session.add(
                        ProviderRecord(
                            slug=rollback_slug,
                            display_name="Should Rollback",
                            provider_type="local",
                            adapter_type="ollama",
                            protocol="ollama_rest",
                        )
                    )
                    await session.flush()
                    raise RuntimeError("intentional-rollback")

        async with factory() as session:
            rolled_back = (
                await session.execute(
                    select(ProviderRecord).where(ProviderRecord.slug == rollback_slug)
                )
            ).scalar_one_or_none()
            assert rolled_back is None

        # 4. Foreign key enforcement on models.provider_id
        with pytest.raises(IntegrityError):
            async with factory() as session:
                async with session.begin():
                    session.add(
                        ModelRecord(
                            provider_id=str(uuid.uuid4()),
                            model_id="orphan-model",
                        )
                    )

        # 5. DELETE cleanup & verification
        async with factory() as session:
            async with session.begin():
                rec = (
                    await session.execute(
                        select(ProviderRecord).where(ProviderRecord.slug == provider_slug)
                    )
                ).scalar_one()
                await session.delete(rec)

        async with factory() as session:
            gone = (
                await session.execute(
                    select(ProviderRecord).where(ProviderRecord.slug == provider_slug)
                )
            ).scalar_one_or_none()
            assert gone is None
    finally:
        await dispose_db_engine()


@pytest.mark.skipif(
    not LIVE_POSTGRES_URL,
    reason="LIVE_POSTGRES_URL not set; skipping live PostgreSQL integration tests.",
)
async def test_live_postgres_request_failover_and_usage_persistence() -> None:
    """Verify GatewayRequest, ProviderAttempt failover history, and usage aggregation on PostgreSQL."""
    assert LIVE_POSTGRES_URL is not None
    engine = create_async_engine(LIVE_POSTGRES_URL, pool_pre_ping=True)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    suffix = uuid.uuid4().hex[:10]
    req_failover_id = f"req-pg-failover-{suffix}"
    req_nousage_id = f"req-pg-nousage-{suffix}"
    model_name = f"pg-live-model-{suffix}"
    now = datetime.now(timezone.utc)

    try:
        async with factory() as session:
            async with session.begin():
                repo = ObservabilityRepository(session)
                await repo.create_request_with_attempts(
                    request_id=req_failover_id,
                    correlation_id=f"corr-{suffix}",
                    api_key_id="key_pglivetest",
                    requested_model=model_name,
                    selected_provider="gemini",
                    provider_request_id=f"prov-req-{suffix}",
                    status="succeeded",
                    http_status_code=200,
                    requested_at=now - timedelta(seconds=2),
                    completed_at=now,
                    total_duration_ms=42.5,
                    input_tokens=12,
                    output_tokens=8,
                    total_tokens=20,
                    usage_reported=True,
                    actual_cost_usd=0.0,
                    error_category=None,
                    sanitized_error_message=None,
                    retry_count=1,
                    fallback_triggered=True,
                    fallback_from_provider="ollama",
                    is_streaming=False,
                    attempts=[
                        AttemptInsertData(
                            provider_id=None,
                            provider_slug="ollama",
                            model_id=model_name,
                            attempt_sequence=1,
                            attempted_at=now - timedelta(seconds=2),
                            completed_at=now - timedelta(seconds=1),
                            duration_ms=18.0,
                            status="failed",
                            http_status_code=503,
                            failure_category="PROVIDER_UNAVAILABLE",
                            sanitized_failure_reason="Connection refused in test fixture",
                            fallback_triggered=True,
                            succeeded=False,
                        ),
                        AttemptInsertData(
                            provider_id=None,
                            provider_slug="gemini",
                            model_id=model_name,
                            attempt_sequence=2,
                            attempted_at=now - timedelta(seconds=1),
                            completed_at=now,
                            duration_ms=24.5,
                            status="succeeded",
                            http_status_code=200,
                            failure_category=None,
                            sanitized_failure_reason=None,
                            fallback_triggered=True,
                            succeeded=True,
                            provider_request_id=f"prov-req-{suffix}",
                        ),
                    ],
                )

                await repo.create_request_with_attempts(
                    request_id=req_nousage_id,
                    correlation_id=f"corr2-{suffix}",
                    api_key_id="key_pglivetest",
                    requested_model=model_name,
                    selected_provider="ollama",
                    status="failed",
                    http_status_code=503,
                    requested_at=now,
                    completed_at=now,
                    total_duration_ms=5.0,
                    input_tokens=None,
                    output_tokens=None,
                    total_tokens=None,
                    usage_reported=False,
                    actual_cost_usd=None,
                    error_category="NO_ELIGIBLE_PROVIDER",
                    sanitized_error_message="No eligible free provider available.",
                    retry_count=0,
                    fallback_triggered=False,
                    fallback_from_provider=None,
                    is_streaming=False,
                    attempts=[],
                )

        async with factory() as session:
            repo = ObservabilityRepository(session)
            detail = await repo.get_request_by_request_id(req_failover_id)
            assert detail is not None
            assert detail.fallback_triggered is True
            assert len(detail.attempts) == 2
            assert [a.attempt_sequence for a in detail.attempts] == [1, 2]

            failovers, _ = await repo.list_failover_attempts(limit=50, offset=0)
            failover_req_ids = {a.request_id for a in failovers}
            assert req_failover_id in failover_req_ids

            usage = await repo.get_usage_summary(
                filters=RequestFilterParams(model=model_name)
            )
            assert usage["total_requests"] == 2
            assert usage["successful_requests"] == 1
            assert usage["failed_requests"] == 1
            assert usage["requests_with_reported_usage"] == 1
            assert usage["requests_without_reported_usage"] == 1
            assert usage["total_tokens"] == 20
            assert usage["total_reported_cost_usd"] == 0.0
    finally:
        async with factory() as session:
            async with session.begin():
                rows = (
                    await session.execute(
                        select(GatewayRequest).where(
                            GatewayRequest.request_id.in_([req_failover_id, req_nousage_id])
                        )
                    )
                ).scalars().all()
                for r in rows:
                    await session.delete(r)
        await engine.dispose()
