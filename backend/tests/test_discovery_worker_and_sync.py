"""Automated tests for discovery worker, DB registry sync, locking, and security."""

import asyncio
import os

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings, get_settings
from app.core.security import hash_api_key
from app.db import session as db_session_module
from app.db.base import Base
from app.main import create_app
from app.models.audit import AdminAuditLog
from app.models.registry import DiscoveryRunRecord, ModelRecord, ProviderRecord
from app.providers.adapters import AdapterValidator, OpenAICompatibleFreeAdapter
from app.providers.ollama import DiscoveryFetchError, OllamaProvider
from app.services.discovery_service import ProviderDiscoveryService
from app.services.discovery_worker import DiscoveryWorker


async def _setup_sqlite_db(monkeypatch):  # type: ignore[no-untyped-def]
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(db_session_module, "_engine", engine)
    monkeypatch.setattr(db_session_module, "_session_factory", factory)
    return engine, factory


async def test_ollama_discovery_deduplicates_handles_timeout_and_invalid_payload(
    monkeypatch,
) -> None:
    """Verify Ollama catalog deduplication, timeout retry, and invalid JSON handling."""
    # 1. Duplicate model handling
    def dup_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "models": [
                    {"name": "llama3.2:3b", "size": 2000},
                    {"name": "llama3.2:3b", "size": 2000},
                    {"name": "qwen2.5:7b", "size": 4000},
                ]
            },
        )

    orig_client = httpx.AsyncClient
    dup_transport = httpx.MockTransport(dup_handler)
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **kw: orig_client(*a, transport=dup_transport, **kw),
    )

    ollama = OllamaProvider(base_url="http://localhost:11434", max_retries=1)
    models = await ollama.discover_catalog()
    assert [m.model_id for m in models] == ["llama3.2:3b", "qwen2.5:7b"]

    # 2. Provider timeout with retry
    calls = 0

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("timed out", request=request)

    timeout_transport = httpx.MockTransport(timeout_handler)
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **kw: orig_client(*a, transport=timeout_transport, **kw),
    )
    with pytest.raises(DiscoveryFetchError):
        await ollama.discover_catalog()
    assert calls == 2  # initial + 1 retry

    # 3. Invalid catalog payload
    bad_transport = httpx.MockTransport(
        lambda _req: httpx.Response(200, json={"unexpected": "shape"})
    )
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **kw: orig_client(*a, transport=bad_transport, **kw),
    )
    with pytest.raises(DiscoveryFetchError):
        await ollama.discover_catalog()


async def test_openai_compatible_discovery_blocks_untrusted_http_and_parses_metadata(
    monkeypatch,
) -> None:
    """Verify credentials are never sent over plain HTTP and official metadata is parsed."""
    insecure = OpenAICompatibleFreeAdapter(
        name="groq",
        display_name="Groq",
        base_url="http://untrusted.example.com/v1",
        api_key="gsk_secret",
    )
    with pytest.raises(DiscoveryFetchError):
        await insecure.discover_catalog()

    res = AdapterValidator.validate(
        adapter_type="openai_compatible",
        protocol="openai_chat",
        base_url="http://untrusted.example.com/v1",
        auth_required=True,
        has_credential=True,
        requires_billing=False,
        zero_paid_api_policy=True,
    )
    assert not res.valid

    orig_client = httpx.AsyncClient
    ok_transport = httpx.MockTransport(
        lambda _req: httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "llama-3.1-8b-instant",
                        "context_window": 131072,
                        "max_completion_tokens": 8192,
                        "active": True,
                    }
                ]
            },
        )
    )
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **kw: orig_client(*a, transport=ok_transport, **kw),
    )
    groq = OpenAICompatibleFreeAdapter(
        name="groq",
        display_name="Groq",
        base_url="https://api.groq.com/openai/v1",
        api_key="gsk_test_key",
    )
    catalog = await groq.discover_catalog()
    assert len(catalog) == 1
    assert catalog[0].model_id == "llama-3.1-8b-instant"
    assert catalog[0].context_window == 131072
    assert catalog[0].max_output_tokens == 8192


async def test_db_discovery_sync_updates_deprecates_preserves_on_failure_and_blocks_paid(
    monkeypatch,
) -> None:
    """Verify DB sync additions, metadata updates, deprecations, non-destructive failure, and paid block."""
    engine, factory = await _setup_sqlite_db(monkeypatch)
    settings = Settings(_env_file=None, database_url="sqlite+aiosqlite:///:memory:")
    service = ProviderDiscoveryService()

    async with factory() as session:
        async with session.begin():
            ollama_rec = ProviderRecord(
                slug="ollama",
                display_name="Ollama Local",
                provider_type="local",
                adapter_type="ollama",
                protocol="ollama_rest",
                base_url="http://localhost:11434",
                auth_required=False,
                free_tier_eligible=True,
                requires_billing=False,
                status="configured",
                is_enabled=True,
                adapter_validated=True,
                discovery_source_type="api",
            )
            paid_rec = ProviderRecord(
                slug="paid-vendor",
                display_name="Paid Vendor",
                provider_type="hosted",
                adapter_type="openai_compatible",
                protocol="openai_chat",
                base_url="https://api.paid.example/v1",
                auth_required=True,
                free_tier_eligible=False,
                requires_billing=True,
                status="configured",
                is_enabled=True,
                adapter_validated=False,
                discovery_source_type="api",
            )
            session.add_all([ollama_rec, paid_rec])

    orig_client = httpx.AsyncClient

    # Run 1: Initial discovery finds m1 & m2
    t1 = httpx.MockTransport(
        lambda _req: httpx.Response(
            200, json={"models": [{"name": "m1"}, {"name": "m2"}]}
        )
    )
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda *a, **kw: orig_client(*a, transport=t1, **kw)
    )
    async with factory() as session:
        async with session.begin():
            p = (
                await session.execute(
                    select(ProviderRecord).where(ProviderRecord.slug == "ollama")
                )
            ).scalar_one()
            paid = (
                await session.execute(
                    select(ProviderRecord).where(ProviderRecord.slug == "paid-vendor")
                )
            ).scalar_one()
            run1 = await service.sync_provider(
                session=session, provider=p, settings=settings, trigger_type="manual"
            )
            assert run1.status == "completed"
            assert run1.models_added == 2
            assert p.last_successful_sync_at is not None

            paid_run = await service.sync_provider(
                session=session, provider=paid, settings=settings, trigger_type="manual"
            )
            assert paid_run.status == "skipped"
            assert "zero-paid-API" in (paid_run.error_message or "")

    # Run 2: m2 removed -> deprecated (preserved!), m3 added
    t2 = httpx.MockTransport(
        lambda _req: httpx.Response(
            200, json={"models": [{"name": "m1"}, {"name": "m3"}]}
        )
    )
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda *a, **kw: orig_client(*a, transport=t2, **kw)
    )
    async with factory() as session:
        async with session.begin():
            p = (
                await session.execute(
                    select(ProviderRecord).where(ProviderRecord.slug == "ollama")
                )
            ).scalar_one()
            run2 = await service.sync_provider(
                session=session, provider=p, settings=settings, trigger_type="scheduled"
            )
            assert run2.status == "completed"
            assert run2.models_added == 1
            assert run2.models_deprecated == 1

    # Run 3: Discovery fails -> existing models preserved and marked discovery_failed
    t3 = httpx.MockTransport(lambda _req: httpx.Response(500))
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda *a, **kw: orig_client(*a, transport=t3, **kw)
    )
    async with factory() as session:
        async with session.begin():
            p = (
                await session.execute(
                    select(ProviderRecord).where(ProviderRecord.slug == "ollama")
                )
            ).scalar_one()
            prev_sync = p.last_successful_sync_at
            run3 = await service.sync_provider(
                session=session, provider=p, settings=settings, trigger_type="scheduled"
            )
            assert run3.status == "failed"
            assert p.last_successful_sync_at == prev_sync

    async with factory() as session:
        models = (await session.execute(select(ModelRecord))).scalars().all()
        by_id = {m.model_id: m for m in models}
        assert len(by_id) == 3  # None deleted!
        assert by_id["m2"].is_deprecated is True
        assert by_id["m2"].verification_status == "deprecated"
        assert by_id["m1"].verification_status == "discovery_failed"
        runs = (await session.execute(select(DiscoveryRunRecord))).scalars().all()
        assert len(runs) == 4

    await engine.dispose()


async def test_discovery_worker_prevents_concurrent_and_redis_locked_runs(
    monkeypatch,
) -> None:
    """Verify local overlap prevention and Redis distributed lock contention handling."""
    engine, factory = await _setup_sqlite_db(monkeypatch)
    settings = Settings(_env_file=None, database_url="sqlite+aiosqlite:///:memory:")

    class _SlowService(ProviderDiscoveryService):
        async def sync_provider(self, **kwargs):  # type: ignore[override]
            await asyncio.sleep(0.15)
            return await super().sync_provider(**kwargs)

    async with factory() as session:
        async with session.begin():
            session.add(
                ProviderRecord(
                    slug="ollama",
                    display_name="Ollama",
                    provider_type="local",
                    adapter_type="ollama",
                    protocol="ollama_rest",
                    base_url="http://localhost:11434",
                    is_enabled=True,
                    adapter_validated=True,
                    discovery_source_type="manual",
                )
            )

    worker = DiscoveryWorker(settings=settings, discovery_service=_SlowService())
    r1_task = asyncio.create_task(worker.run_once(trigger_type="manual"))
    await asyncio.sleep(0.03)
    r2 = await worker.run_once(trigger_type="manual")
    r1 = await r1_task

    assert r1.status == "completed"
    assert r2.status == "already_running"

    # Redis distributed lock held by another instance
    class _LockedRedis:
        async def set(self, *args, **kwargs) -> bool:
            return False

        async def eval(self, *args, **kwargs) -> int:
            return 0

    locked_worker = DiscoveryWorker(
        settings=settings,
        redis_client_override=_LockedRedis(),  # type: ignore[arg-type]
    )
    locked_report = await locked_worker.run_once(trigger_type="scheduled")
    assert locked_report.status == "lock_held"

    await engine.dispose()


async def test_manual_discovery_refresh_authorization_and_admin_endpoints(
    monkeypatch,
) -> None:
    """Verify admin authorization on POST /admin/discovery/refresh, status, history, and models."""
    engine, factory = await _setup_sqlite_db(monkeypatch)
    gw_hash = hash_api_key("gw_user", pepper="p")
    admin_hash = hash_api_key("gw_admin", pepper="p")

    settings = Settings(
        _env_file=None,
        environment="test",
        database_url="sqlite+aiosqlite:///:memory:",
        require_gateway_api_key=True,
        gateway_api_key_hashes=[gw_hash],
        require_admin_api_key=True,
        admin_api_key_hashes=[admin_hash],
        gateway_api_key_pepper="p",
        discovery_enabled=False,
    )

    async with factory() as session:
        async with session.begin():
            session.add(
                ProviderRecord(
                    slug="ollama",
                    display_name="Ollama Local",
                    provider_type="local",
                    adapter_type="ollama",
                    protocol="ollama_rest",
                    base_url="http://localhost:11434",
                    auth_required=False,
                    free_tier_eligible=True,
                    requires_billing=False,
                    status="configured",
                    is_enabled=True,
                    adapter_validated=True,
                    discovery_source_type="api",
                )
            )

    orig_client = httpx.AsyncClient
    mock_transport = httpx.MockTransport(
        lambda _req: httpx.Response(200, json={"models": [{"name": "llama3.2:3b"}]})
    )
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda *a, **kw: orig_client(*a, transport=mock_transport, **kw)
    )
    monkeypatch.setattr("app.main.init_db_engine", lambda _s: engine)
    monkeypatch.setattr("app.main.dispose_db_engine", lambda: _noop_async())

    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings

    with TestClient(app) as client:
        assert client.post("/admin/discovery/refresh").status_code == 401
        assert (
            client.post(
                "/admin/discovery/refresh",
                headers={"Authorization": "Bearer gw_user"},
            ).status_code
            == 403
        )

        admin_hdr = {"Authorization": "Bearer gw_admin"}
        refresh_resp = client.post("/admin/discovery/refresh", headers=admin_hdr)
        assert refresh_resp.status_code == 200
        body = refresh_resp.json()
        assert body["status"] == "completed"
        assert body["audit_persisted"] is True
        assert body["results"][0]["provider_slug"] == "ollama"
        assert body["results"][0]["models_added"] == 1

        status_resp = client.get("/admin/discovery/status", headers=admin_hdr)
        assert status_resp.status_code == 200
        assert status_resp.json()["last_run_at"] is not None

        hist_resp = client.get("/admin/discovery/history", headers=admin_hdr)
        assert hist_resp.status_code == 200
        assert hist_resp.json()["total"] == 1

        models_resp = client.get("/admin/models?provider=ollama", headers=admin_hdr)
        assert models_resp.status_code == 200
        assert models_resp.json()["items"][0]["model_id"] == "llama3.2:3b"
        assert models_resp.json()["items"][0]["verification_status"] == "available"

    async with factory() as verify_session:
        audits = (await verify_session.execute(select(AdminAuditLog))).scalars().all()
        assert any(a.action == "manual_discovery_refresh" for a in audits)

    await engine.dispose()


@pytest.mark.skipif(
    not os.getenv("LIVE_OLLAMA_URL"),
    reason="LIVE_OLLAMA_URL not set; skipping live local Ollama discovery test.",
)
async def test_live_local_ollama_discovery() -> None:
    """Verify real discovery against a running local Ollama daemon when opted in."""
    url = os.environ["LIVE_OLLAMA_URL"]
    provider = OllamaProvider(base_url=url, timeout_seconds=3.0)
    models = await provider.discover_catalog()
    assert isinstance(models, list)


async def _noop_async() -> None:
    return None
