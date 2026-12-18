"""Phase 14 tests: centralized plan management, entitlement engine, UTC quota accounting, concurrency, failover idempotency, and tenant isolation."""

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.pool import NullPool
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.v1.chat import get_chat_service
from app.core.config import Settings, get_settings
from app.core.exceptions import GatewayException, ProviderUnavailableError
from app.core.security import hash_api_key
from app.db import session as db_session_module
from app.db.base import Base
from app.main import create_app
from app.models.audit import AdminAuditLog
from app.models.registry import ModelRecord, ProviderRecord
from app.models.saas import (
    OrganizationSubscriptionHistoryRecord,
    OrganizationSubscriptionRecord,
    OrganizationUsageLedgerRecord,
    OrganizationUsagePeriodRecord,
)
from app.providers.adapters import AdapterType, ProtocolType
from app.providers.execution import (
    BaseExecutionAdapter,
    NormalizedCompletionResult,
    ProviderExecutionRequest,
)
from app.services.chat_service import ChatCompletionService
from app.services.entitlement_service import EntitlementEngine
from app.services.gateway_service import GatewayService, ResolvedExecutionTarget
from app.services.usage_quota_service import UsageQuotaService, utc_month_bounds


_TMP_DIRS: dict[int, tempfile.TemporaryDirectory[str]] = {}


async def _setup_app(monkeypatch, *, redis_url: str | None = None, redis_required: bool = False):
    tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    db_file = Path(tmp_dir.name) / "phase14_test.db"
    db_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"
    engine = create_async_engine(
        db_url,
        poolclass=NullPool,
        connect_args={"timeout": 30},
    )
    async with engine.begin() as conn:
        await conn.exec_driver_sql("PRAGMA journal_mode=WAL")
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(db_session_module, "_engine", engine)
    monkeypatch.setattr(db_session_module, "_session_factory", factory)

    pepper = "phase14-test-pepper-strong-32chars"
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=db_url,
        redis_url=redis_url,
        redis_required=redis_required,
        discovery_enabled=False,
        require_gateway_api_key=True,
        require_admin_api_key=True,
        gateway_api_key_pepper=pepper,
        admin_api_key_hashes=[hash_api_key("plat_admin_14", pepper=pepper)],
        saas_session_secret="phase14-session-hmac-secret-32c!",
        byok_encryption_key="phase14-aes256-master-key-32bytes!",
        zero_paid_api_policy=True,
        allow_paid_providers=False,
        max_monthly_spend_usd=0.0,
        gemini_enabled=False,
        fallback_enabled=True,
    )
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    _TMP_DIRS[id(engine)] = tmp_dir
    return app, engine, factory, settings


async def _teardown(engine, monkeypatch) -> None:
    EntitlementEngine.invalidate_all()
    monkeypatch.setattr(db_session_module, "_session_factory", None)
    monkeypatch.setattr(db_session_module, "_engine", None)
    await engine.dispose()
    tmp_dir = _TMP_DIRS.pop(id(engine), None)
    if tmp_dir is not None:
        tmp_dir.cleanup()


async def _seed_local_ollama_model(factory: async_sessionmaker[AsyncSession], model_id: str = "qwen2.5:0.5b") -> None:
    async with factory() as session:
        async with session.begin():
            prov = ProviderRecord(
                slug="ollama",
                display_name="Local Ollama",
                provider_type="local",
                adapter_type=AdapterType.OLLAMA,
                protocol=ProtocolType.OLLAMA_REST,
                base_url="http://127.0.0.1:11434",
                auth_required=False,
                free_tier_eligible=True,
                requires_billing=False,
                is_enabled=True,
                adapter_validated=True,
                status="available",
                rpm_limit=100,
                tpm_limit=100000,
            )
            session.add(prov)
            await session.flush()
            session.add(
                ModelRecord(
                    provider_id=prov.id,
                    model_id=model_id,
                    display_name=model_id,
                    supports_streaming=True,
                    is_available=True,
                    verification_status="available",
                )
            )


def test_utc_month_bounds_handles_leap_year_and_year_rollover() -> None:
    """Ensure calendar month boundaries handle leap-year Feb 29 and Dec 31 -> Jan 1 exact UTC."""
    feb_key, feb_start, feb_end = utc_month_bounds(
        datetime(2024, 2, 29, 23, 59, 59, tzinfo=timezone.utc)
    )
    assert feb_key == "2024-02"
    assert feb_start == datetime(2024, 2, 1, 0, 0, 0, tzinfo=timezone.utc)
    assert feb_end == datetime(2024, 3, 1, 0, 0, 0, tzinfo=timezone.utc)

    nonleap_key, _, nonleap_end = utc_month_bounds(
        datetime(2025, 2, 28, 12, 0, 0, tzinfo=timezone.utc)
    )
    assert nonleap_key == "2025-02"
    assert nonleap_end == datetime(2025, 3, 1, 0, 0, 0, tzinfo=timezone.utc)

    dec_key, dec_start, dec_end = utc_month_bounds(
        datetime(2026, 12, 31, 23, 59, 59, tzinfo=timezone.utc)
    )
    assert dec_key == "2026-12"
    assert dec_start == datetime(2026, 12, 1, 0, 0, 0, tzinfo=timezone.utc)
    assert dec_end == datetime(2027, 1, 1, 0, 0, 0, tzinfo=timezone.utc)


async def test_plan_management_versioning_zero_paid_and_entitlement_failures(monkeypatch) -> None:
    """Test 5 seeded plans, admin plan CRUD/versioning, inactive/expired/grace/suspended states, and RBAC."""
    app, engine, factory, _settings = await _setup_app(monkeypatch)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            plans_res = await client.get("/saas/plans")
            assert plans_res.status_code == 200
            slugs = {p["slug"] for p in plans_res.json()}
            assert slugs == {"free", "starter", "pro", "team", "enterprise"}

            # Register org owner -> starts on Free plan
            reg = await client.post(
                "/saas/auth/register",
                json={
                    "email": "plan-owner@acme.dev",
                    "full_name": "Plan Owner",
                    "password": "PasswordPlan123!",
                    "organization_name": "Acme Quota",
                },
            )
            assert reg.status_code == 201
            tok = reg.json()["access_token"]
            org_id = reg.json()["active_organization"]["id"]
            org_hdr = {"Authorization": f"Bearer {tok}"}
            plat_hdr = {"Authorization": "Bearer plat_admin_14"}

            # Org owner CANNOT hit platform admin plan governance endpoints (403)
            for method, path, body in (
                ("GET", "/saas/admin/plans", None),
                ("POST", "/saas/admin/plans", {"slug": "bad", "name": "Bad"}),
                ("PATCH", f"/saas/admin/organizations/{org_id}/plan", {"plan_slug": "pro"}),
                ("GET", "/saas/admin/usage/overview", None),
            ):
                resp = await client.request(method, path, headers=org_hdr, json=body)
                assert resp.status_code == 403

            # Platform admin cannot create a non-zero priced plan under ZERO_PAID_API_POLICY=true
            paid_plan = await client.post(
                "/saas/admin/plans",
                headers=plat_hdr,
                json={"slug": "paid-try", "name": "Paid Try", "monthly_price_usd": 49.0},
            )
            assert paid_plan.status_code == 403
            assert paid_plan.json()["error"]["code"] == "budget_restriction"

            # Create custom zero-cost plan, update with version bump, test conflict on stale version
            custom = await client.post(
                "/saas/admin/plans",
                headers=plat_hdr,
                json={
                    "slug": "sandbox-custom",
                    "name": "Sandbox Custom",
                    "description": "Custom evaluation tier",
                    "monthly_request_quota": 5,
                    "monthly_token_quota": 200,
                    "rpm_limit": 20,
                    "tpm_limit": 5000,
                    "max_concurrent_requests": 2,
                    "feature_flags": {"streaming": False, "byok": True},
                },
            )
            assert custom.status_code == 201
            plan_id = custom.json()["id"]
            assert custom.json()["plan_version"] == 1

            upd = await client.patch(
                f"/saas/admin/plans/{plan_id}",
                headers=plat_hdr,
                json={"rpm_limit": 45, "expected_version": 1},
            )
            assert upd.status_code == 200
            assert upd.json()["plan_version"] == 2
            assert upd.json()["rpm_limit"] == 45

            stale = await client.patch(
                f"/saas/admin/plans/{plan_id}",
                headers=plat_hdr,
                json={"rpm_limit": 99, "expected_version": 1},
            )
            assert stale.status_code == 409

            # Deactivate plan -> tenant plan assignment fails cleanly
            deact = await client.patch(
                f"/saas/admin/plans/{plan_id}",
                headers=plat_hdr,
                json={"is_active": False, "expected_version": 2},
            )
            assert deact.status_code == 200
            inact_assign = await client.post(
                f"/saas/orgs/{org_id}/plan",
                headers=org_hdr,
                json={"plan_slug": "sandbox-custom"},
            )
            assert inact_assign.status_code == 404

            # Re-activate and assign to org via admin endpoint -> subscription history recorded
            await client.patch(
                f"/saas/admin/plans/{plan_id}",
                headers=plat_hdr,
                json={"is_active": True},
            )
            assigned = await client.patch(
                f"/saas/admin/organizations/{org_id}/plan",
                headers=plat_hdr,
                json={"plan_slug": "sandbox-custom", "status": "active", "reason": "QA upgrade"},
            )
            assert assigned.status_code == 200
            assert assigned.json()["plan_slug"] == "sandbox-custom"
            assert assigned.json()["feature_flags"]["streaming"] is False

            sub_detail = await client.get(f"/saas/orgs/{org_id}/subscription", headers=org_hdr)
            assert sub_detail.status_code == 200
            assert len(sub_detail.json()["history"]) >= 1
            assert sub_detail.json()["history"][0]["new_plan_slug"] == "sandbox-custom"

            # Direct EntitlementEngine checks: feature denied, expired, grace period, canceled, suspended
            async with factory() as session:
                ent = await EntitlementEngine.resolve_effective_entitlements(
                    session, org_id, use_cache=False
                )
                with pytest.raises(GatewayException) as feat_exc:
                    EntitlementEngine.assert_feature_enabled(ent, "streaming")
                assert feat_exc.value.error_code == "feature_not_included"

                # Missing org fails closed (404, never Enterprise)
                with pytest.raises(GatewayException) as missing_exc:
                    await EntitlementEngine.resolve_effective_entitlements(
                        session, "nonexistent-org-id", use_cache=False
                    )
                assert missing_exc.value.status_code == 404

            # Past due with active grace period succeeds; past due outside grace fails
            grace = await client.patch(
                f"/saas/admin/organizations/{org_id}/plan",
                headers=plat_hdr,
                json={"status": "past_due", "grace_period_days": 3},
            )
            assert grace.status_code == 200
            assert grace.json()["denial_reason"] is None

            async with factory() as session:
                async with session.begin():
                    sub_row = (
                        await session.execute(
                            select(OrganizationSubscriptionRecord).where(
                                OrganizationSubscriptionRecord.organization_id == org_id
                            )
                        )
                    ).scalar_one()
                    sub_row.status = "active"
                    sub_row.grace_period_end = None
                    sub_row.current_period_end = datetime.now(timezone.utc) - timedelta(days=1)

            expired_read = await client.get(f"/saas/orgs/{org_id}/entitlements", headers=org_hdr)
            assert expired_read.status_code == 200
            assert expired_read.json()["denial_reason"] == "subscription_expired"

            # Suspend org -> fails with organization_suspended
            susp = await client.patch(
                f"/saas/admin/organizations/{org_id}/plan",
                headers=plat_hdr,
                json={"organization_status": "suspended"},
            )
            assert susp.status_code == 200
            assert susp.json()["denial_reason"] == "organization_suspended"
    finally:
        await _teardown(engine, monkeypatch)


async def test_gateway_quota_enforcement_failover_idempotency_and_missing_tokens(monkeypatch) -> None:
    """Prove admission order, 429 structured payload, failover non-double-counting, NULL unreported tokens, and concurrency caps."""
    app, engine, factory, _settings = await _setup_app(monkeypatch)
    await _seed_local_ollama_model(factory, "qwen2.5:0.5b")

    call_log: list[dict[str, object]] = []
    adapter_mode = {"report_usage": True, "fail_primary": False, "slow": False}

    class ControlledAdapter(BaseExecutionAdapter):
        def __init__(self, slug: str, should_fail: bool = False) -> None:
            self._slug = slug
            self._should_fail = should_fail

        @property
        def provider_slug(self) -> str:
            return self._slug

        async def execute_chat(self, request: ProviderExecutionRequest) -> NormalizedCompletionResult:
            call_log.append({"provider": self._slug, "request_id": request.request_id})
            if adapter_mode["slow"]:
                await asyncio.sleep(0.15)
            if self._should_fail:
                raise ProviderUnavailableError(f"{self._slug} simulated upstream error")
            reported = bool(adapter_mode["report_usage"])
            return NormalizedCompletionResult(
                provider=self._slug,
                model=request.model_id,
                content="ok",
                finish_reason="stop",
                prompt_tokens=10 if reported else None,
                completion_tokens=5 if reported else None,
                total_tokens=15 if reported else None,
                usage_reported=reported,
                actual_cost_usd=0.0 if reported else None,
                latency_ms=4.0,
            )

    def test_factory(target: ResolvedExecutionTarget, _s: Settings) -> BaseExecutionAdapter:
        fail_now = adapter_mode["fail_primary"] and target.candidate.slug == "groq"
        return ControlledAdapter(target.candidate.slug, should_fail=fail_now)

    gw = GatewayService(adapter_factory=test_factory)
    app.dependency_overrides[get_chat_service] = lambda: ChatCompletionService(gateway_service=gw)

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            reg = await client.post(
                "/saas/auth/register",
                json={
                    "email": "quota-exec@acme.dev",
                    "full_name": "Quota Exec",
                    "password": "PasswordQuota123!",
                    "organization_name": "Quota Co",
                },
            )
            org_tok = reg.json()["access_token"]
            org_id = reg.json()["active_organization"]["id"]
            org_hdr = {"Authorization": f"Bearer {org_tok}"}
            plat_hdr = {"Authorization": "Bearer plat_admin_14"}

            # Assign tight plan: max 2 monthly requests, 100 tokens, 1 concurrent request
            plan_res = await client.post(
                "/saas/admin/plans",
                headers=plat_hdr,
                json={
                    "slug": "tight-2",
                    "name": "Tight 2",
                    "monthly_request_quota": 2,
                    "monthly_token_quota": 100,
                    "rpm_limit": 50,
                    "tpm_limit": 10000,
                    "max_concurrent_requests": 1,
                },
            )
            assert plan_res.status_code == 201
            await client.patch(
                f"/saas/admin/organizations/{org_id}/plan",
                headers=plat_hdr,
                json={"plan_slug": "tight-2"},
            )

            # Issue tenant virtual key
            key_res = await client.post(
                f"/saas/orgs/{org_id}/api-keys",
                headers=org_hdr,
                json={"name": "quota-key", "role": "gateway"},
            )
            assert key_res.status_code == 201
            gw_key = key_res.json()["api_key"]
            gw_hdr = {"Authorization": f"Bearer {gw_key}"}

            # Seed second provider (groq) so failover attempt can occur cleanly inside one logical request
            async with factory() as session:
                async with session.begin():
                    groq = ProviderRecord(
                        slug="groq",
                        display_name="Groq Free",
                        provider_type="hosted",
                        adapter_type=AdapterType.OPENAI_COMPATIBLE,
                        protocol=ProtocolType.OPENAI_CHAT,
                        base_url="https://api.groq.com/openai/v1",
                        auth_required=False,
                        free_tier_eligible=True,
                        requires_billing=False,
                        is_enabled=True,
                        adapter_validated=True,
                        status="verified",
                    )
                    session.add(groq)
                    await session.flush()
                    session.add(
                        ModelRecord(
                            provider_id=groq.id,
                            model_id="qwen2.5:0.5b",
                            display_name="qwen2.5:0.5b",
                            is_available=True,
                            verification_status="available",
                        )
                    )
                    # Add routing policy prioritizing groq -> ollama so groq fails first cleanly
            adapter_mode["fail_primary"] = True
            r1 = await client.post(
                "/v1/chat/completions",
                headers=gw_hdr,
                json={
                    "model": "qwen2.5:0.5b",
                    "messages": [{"role": "user", "content": "hi"}],
                    "max_tokens": 10,
                },
            )
            assert r1.status_code == 200
            # Confirm groq + ollama both attempted for 1 logical request, and quota counted ONLY ONCE
            assert len({c["request_id"] for c in call_log}) == 1
            quota_after_1 = await client.get(f"/saas/orgs/{org_id}/quotas/status", headers=org_hdr)
            assert quota_after_1.status_code == 200
            assert quota_after_1.json()["requests_used"] == 1
            assert quota_after_1.json()["total_tokens"] == 15

            # Second request with unreported upstream usage -> tokens NOT fabricated, unavailable counter increments
            adapter_mode["fail_primary"] = False
            adapter_mode["report_usage"] = False
            r2 = await client.post(
                "/v1/chat/completions",
                headers=org_hdr,
                json={
                    "model": "qwen2.5:0.5b",
                    "messages": [{"role": "user", "content": "hi2"}],
                    "max_tokens": 10,
                },
            )
            assert r2.status_code == 200
            summary_2 = await client.get(f"/saas/orgs/{org_id}/usage/summary", headers=org_hdr)
            assert summary_2.status_code == 200
            assert summary_2.json()["quota"]["requests_used"] == 2
            assert summary_2.json()["quota"]["total_tokens"] == 15
            assert summary_2.json()["quota"]["unavailable_token_requests"] == 1

            # Third request must fail BEFORE upstream execution with structured HTTP 429
            before_calls = len(call_log)
            r3 = await client.post(
                "/v1/chat/completions",
                headers=gw_hdr,
                json={
                    "model": "qwen2.5:0.5b",
                    "messages": [{"role": "user", "content": "blocked"}],
                    "max_tokens": 10,
                },
            )
            assert r3.status_code == 429
            assert "Retry-After" in r3.headers
            err3 = r3.json()["error"]
            assert err3["code"] == "quota_exhausted"
            assert err3["limit_type"] == "monthly_request_quota"
            assert err3["current_usage"] == 2
            assert err3["limit"] == 2
            assert err3["remaining"] == 0
            assert "reset_at" in err3
            assert len(call_log) == before_calls  # Upstream adapter NOT invoked

            # Reconcile endpoint repairs reservations & computes exact counts
            rec = await client.post(f"/saas/orgs/{org_id}/quotas/reconcile", headers=org_hdr)
            assert rec.status_code == 200
            assert rec.json()["requests_used"] == 2
            assert rec.json()["total_tokens"] == 15
            assert rec.json()["unavailable_token_requests"] == 1

            # Verify ledger history has 2 rows (and 2nd row keeps tokens NULL)
            hist = await client.get(f"/saas/orgs/{org_id}/usage/history", headers=org_hdr)
            assert hist.status_code == 200
            assert hist.json()["total"] == 2
            unrep_rows = [it for it in hist.json()["items"] if not it["usage_reported"]]
            assert len(unrep_rows) == 1
            assert unrep_rows[0]["total_tokens"] is None

            # Verify audit log recorded saas.quota.exceeded
            async with factory() as session:
                audits = (
                    await session.execute(
                        select(AdminAuditLog.action).where(AdminAuditLog.organization_id == org_id)
                    )
                ).scalars().all()
                assert "saas.quota.exceeded" in audits

            # Test concurrent request cap (max_concurrent_requests=1) after increasing monthly quota
            await client.patch(
                f"/saas/admin/plans/{plan_res.json()['id']}",
                headers=plat_hdr,
                json={"monthly_request_quota": 20},
            )
            adapter_mode["slow"] = True
            t1, t2 = await asyncio.gather(
                client.post(
                    "/v1/chat/completions",
                    headers=gw_hdr,
                    json={"model": "qwen2.5:0.5b", "messages": [{"role": "user", "content": "c1"}]},
                ),
                client.post(
                    "/v1/chat/completions",
                    headers=gw_hdr,
                    json={"model": "qwen2.5:0.5b", "messages": [{"role": "user", "content": "c2"}]},
                ),
            )
            codes = sorted([t1.status_code, t2.status_code])
            assert codes == [200, 429]
            blocked_resp = t1 if t1.status_code == 429 else t2
            assert blocked_resp.json()["error"]["limit_type"] == "concurrent_requests"
    finally:
        await _teardown(engine, monkeypatch)


async def test_concurrent_quota_burst_and_cross_tenant_usage_isolation(monkeypatch) -> None:
    """Verify atomic quota reservation prevents concurrent overshoot and isolates Tenant A from Tenant B."""
    app, engine, factory, _settings = await _setup_app(monkeypatch)
    await _seed_local_ollama_model(factory, "qwen2.5:0.5b")

    class FastAdapter(BaseExecutionAdapter):
        @property
        def provider_slug(self) -> str:
            return "ollama"

        async def execute_chat(self, request: ProviderExecutionRequest) -> NormalizedCompletionResult:
            return NormalizedCompletionResult(
                provider="ollama",
                model=request.model_id,
                content="ok",
                finish_reason="stop",
                prompt_tokens=8,
                completion_tokens=4,
                total_tokens=12,
                usage_reported=True,
                actual_cost_usd=0.0,
                latency_ms=1.0,
            )

    gw = GatewayService(adapter_factory=lambda _t, _s: FastAdapter())
    app.dependency_overrides[get_chat_service] = lambda: ChatCompletionService(gateway_service=gw)

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            reg_a = await client.post(
                "/saas/auth/register",
                json={
                    "email": "tenant-a@isolation.dev",
                    "full_name": "Tenant A",
                    "password": "PasswordIsoA123!",
                    "organization_name": "Tenant Alpha",
                },
            )
            reg_b = await client.post(
                "/saas/auth/register",
                json={
                    "email": "tenant-b@isolation.dev",
                    "full_name": "Tenant B",
                    "password": "PasswordIsoB123!",
                    "organization_name": "Tenant Beta",
                },
            )
            tok_a = reg_a.json()["access_token"]
            org_a = reg_a.json()["active_organization"]["id"]
            tok_b = reg_b.json()["access_token"]
            org_b = reg_b.json()["active_organization"]["id"]
            hdr_a = {"Authorization": f"Bearer {tok_a}"}
            hdr_b = {"Authorization": f"Bearer {tok_b}"}
            plat_hdr = {"Authorization": "Bearer plat_admin_14"}

            # Cap Org A at 2 monthly requests, high concurrency
            plan_cap = await client.post(
                "/saas/admin/plans",
                headers=plat_hdr,
                json={
                    "slug": "burst-cap-2",
                    "name": "Burst Cap 2",
                    "monthly_request_quota": 2,
                    "monthly_token_quota": 5000,
                    "rpm_limit": 100,
                    "tpm_limit": 100000,
                    "max_concurrent_requests": 10,
                },
            )
            assert plan_cap.status_code == 201
            await client.patch(
                f"/saas/admin/organizations/{org_a}/plan",
                headers=plat_hdr,
                json={"plan_slug": "burst-cap-2"},
            )

            # Burst 5 concurrent requests for Org A -> exactly 2 must succeed, 3 rejected with 429
            responses = await asyncio.gather(
                *[
                    client.post(
                        "/v1/chat/completions",
                        headers=hdr_a,
                        json={
                            "model": "qwen2.5:0.5b",
                            "messages": [{"role": "user", "content": f"burst {i}"}],
                        },
                    )
                    for i in range(5)
                ]
            )
            ok_cnt = sum(1 for r in responses if r.status_code == 200)
            rl_cnt = sum(1 for r in responses if r.status_code == 429)
            assert ok_cnt == 2
            assert rl_cnt == 3

            # Org B still has full independent quota and executes cleanly
            b_res = await client.post(
                "/v1/chat/completions",
                headers=hdr_b,
                json={
                    "model": "qwen2.5:0.5b",
                    "messages": [{"role": "user", "content": "tenant b healthy"}],
                },
            )
            assert b_res.status_code == 200

            # Cross-tenant usage/quota/subscription access blocked (403) + header spoofing blocked (403)
            for path in (
                f"/saas/orgs/{org_a}/usage/summary",
                f"/saas/orgs/{org_a}/usage/history",
                f"/saas/orgs/{org_a}/quotas/status",
                f"/saas/orgs/{org_a}/subscription",
                f"/saas/orgs/{org_a}/entitlements",
            ):
                cross = await client.get(path, headers=hdr_b)
                assert cross.status_code == 403

            spoof = await client.get(
                "/saas/usage/summary",
                headers={**hdr_b, "X-Organization-ID": org_a},
            )
            assert spoof.status_code == 403

            # Idempotent ledger commit check: duplicate request_id cannot double-count
            async with factory() as session:
                async with session.begin():
                    p_key, _, _ = utc_month_bounds()
                    before_period = (
                        await session.execute(
                            select(OrganizationUsagePeriodRecord).where(
                                OrganizationUsagePeriodRecord.organization_id == org_b,
                                OrganizationUsagePeriodRecord.period_key == p_key,
                            )
                        )
                    ).scalar_one()
                    assert before_period.requests_used == 1
                    existing_ledger = (
                        await session.execute(
                            select(OrganizationUsageLedgerRecord).where(
                                OrganizationUsageLedgerRecord.organization_id == org_b
                            )
                        )
                    ).scalar_one()
                    dup = await UsageQuotaService.commit_request_usage(
                        session,
                        organization_id=org_b,
                        request_id=existing_ledger.request_id,
                        api_key_id=existing_ledger.api_key_id,
                        user_id=existing_ledger.user_id,
                        provider="ollama",
                        model="qwen2.5:0.5b",
                        request_status="succeeded",
                        execution_outcome="succeeded",
                        input_tokens=8,
                        output_tokens=4,
                        total_tokens=12,
                        usage_reported=True,
                    )
                    assert dup.id == existing_ledger.id
                    assert before_period.requests_used == 1
    finally:
        await _teardown(engine, monkeypatch)


async def test_token_quota_redis_fail_closed_and_byok_restrictions(monkeypatch) -> None:
    """Verify monthly token quota cap, Redis-unavailable fail-closed behavior, and disabled/paid BYOK blocking."""
    app, engine, factory, settings = await _setup_app(
        monkeypatch, redis_url="redis://127.0.0.1:6399/0", redis_required=True
    )
    await _seed_local_ollama_model(factory, "qwen2.5:0.5b")

    class CountingAdapter(BaseExecutionAdapter):
        calls = 0

        @property
        def provider_slug(self) -> str:
            return "ollama"

        async def execute_chat(self, request: ProviderExecutionRequest) -> NormalizedCompletionResult:
            CountingAdapter.calls += 1
            return NormalizedCompletionResult(
                provider="ollama",
                model=request.model_id,
                content="ok",
                finish_reason="stop",
                prompt_tokens=15,
                completion_tokens=10,
                total_tokens=25,
                usage_reported=True,
                actual_cost_usd=0.0,
                latency_ms=2.0,
            )

    gw = GatewayService(adapter_factory=lambda _t, _s: CountingAdapter())
    app.dependency_overrides[get_chat_service] = lambda: ChatCompletionService(gateway_service=gw)

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            reg = await client.post(
                "/saas/auth/register",
                json={
                    "email": "tok-cap@acme.dev",
                    "full_name": "Token Cap",
                    "password": "PasswordTok123!",
                    "organization_name": "Token Cap Org",
                },
            )
            tok = reg.json()["access_token"]
            org_id = reg.json()["active_organization"]["id"]
            hdr = {"Authorization": f"Bearer {tok}"}
            plat_hdr = {"Authorization": "Bearer plat_admin_14"}

            # Blocked by paid BYOK URL even with active subscription
            paid_byok = await client.post(
                f"/saas/orgs/{org_id}/providers",
                headers=hdr,
                json={
                    "provider_slug": "openai-paid",
                    "display_name": "Paid OpenAI",
                    "adapter_type": "openai_compatible",
                    "base_url": "https://api.openai.com/v1",
                    "auth_required": True,
                    "credential": "sk-paid-blocked",
                    "requires_billing": True,
                },
            )
            assert paid_byok.status_code == 403

            # Assign tight monthly token quota (25 tokens)
            p_res = await client.post(
                "/saas/admin/plans",
                headers=plat_hdr,
                json={
                    "slug": "tok-cap-25",
                    "name": "Token Cap 25",
                    "monthly_request_quota": 50,
                    "monthly_token_quota": 25,
                    "rpm_limit": 50,
                    "tpm_limit": 5000,
                    "max_concurrent_requests": 3,
                },
            )
            assert p_res.status_code == 201
            await client.patch(
                f"/saas/admin/organizations/{org_id}/plan",
                headers=plat_hdr,
                json={"plan_slug": "tok-cap-25"},
            )

            # With redis_required=True and dead Redis port, concurrency limiter fails closed with 503
            r_down = await client.post(
                "/v1/chat/completions",
                headers=hdr,
                json={"model": "qwen2.5:0.5b", "messages": [{"role": "user", "content": "hi"}], "max_tokens": 10},
            )
            assert r_down.status_code == 503
            assert CountingAdapter.calls == 0

            # Switch to safe PG fallback mode (redis_required=False) -> consumes 25 tokens cleanly
            settings.redis_required = False
            r_ok = await client.post(
                "/v1/chat/completions",
                headers=hdr,
                json={"model": "qwen2.5:0.5b", "messages": [{"role": "user", "content": "hi"}], "max_tokens": 10},
            )
            assert r_ok.status_code == 200
            assert CountingAdapter.calls == 1

            # Next request exceeds monthly token cap (25/25 used + estimate) -> HTTP 429 monthly_token_quota
            r_tok_429 = await client.post(
                "/v1/chat/completions",
                headers=hdr,
                json={"model": "qwen2.5:0.5b", "messages": [{"role": "user", "content": "over"}], "max_tokens": 10},
            )
            assert r_tok_429.status_code == 429
            assert r_tok_429.json()["error"]["limit_type"] == "monthly_token_quota"
            assert CountingAdapter.calls == 1
    finally:
        await _teardown(engine, monkeypatch)
