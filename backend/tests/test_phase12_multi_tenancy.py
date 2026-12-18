"""Phase 12 Commercial SaaS multi-tenancy, RBAC, SecretVault BYOK, entitlements, and isolation tests."""

import asyncio

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.core.logging import redact_sensitive_text
from app.core.security import SecretVault, hash_api_key
from app.db import session as db_session_module
from app.db.base import Base
from app.main import create_app
from app.models.observability import GatewayRequest
from app.models.registry import ModelRecord, ProviderRecord
from app.providers.adapters import AdapterType, ProtocolType
from app.providers.execution import (
    BaseExecutionAdapter,
    NormalizedCompletionResult,
    ProviderExecutionRequest,
)
from app.reliability.rate_limiter import DistributedRateLimiter, _RELEASE_LUA, _RESERVE_LUA
from app.repositories.observability_repository import ObservabilityRepository
from app.services.gateway_service import GatewayService


class _InMemoryRateRedis:
    """Minimal in-memory Redis test double matching DistributedRateLimiter Lua contracts."""

    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.kv: dict[str, int] = {}

    async def ping(self) -> bool:
        return True

    async def eval(self, script: str, numkeys: int, *args: str):  # type: ignore[no-untyped-def]
        keys = args[:numkeys]
        argv = args[numkeys:]
        async with self.lock:
            if script == _RESERVE_LUA:
                rpm_key, tpm_key = keys
                rpm_lim, tpm_lim, est_tok, ttl = (int(argv[0]), int(argv[1]), int(argv[2]), int(argv[3]))
                cur_r, cur_t = self.kv.get(rpm_key, 0), self.kv.get(tpm_key, 0)
                if rpm_lim > 0 and (cur_r + 1) > rpm_lim:
                    return [0, "rpm", cur_r, cur_t, ttl]
                if tpm_lim > 0 and est_tok > 0 and (cur_t + est_tok) > tpm_lim:
                    return [0, "tpm", cur_r, cur_t, ttl]
                self.kv[rpm_key] = cur_r + 1
                if est_tok > 0:
                    self.kv[tpm_key] = cur_t + est_tok
                return [1, "ok", self.kv[rpm_key], self.kv.get(tpm_key, 0), ttl]
            if script == _RELEASE_LUA:
                rpm_key, tpm_key = keys
                r_dec, t_dec = int(argv[0]), int(argv[1])
                if r_dec > 0:
                    self.kv[rpm_key] = max(0, self.kv.get(rpm_key, 0) - r_dec)
                if t_dec > 0:
                    self.kv[tpm_key] = max(0, self.kv.get(tpm_key, 0) - t_dec)
                return [self.kv.get(rpm_key, 0), self.kv.get(tpm_key, 0)]
            return 0


async def _setup_sqlite_saas_app(monkeypatch, *, rate_rpm: int = 30):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(db_session_module, "_engine", engine)
    monkeypatch.setattr(db_session_module, "_session_factory", factory)

    pepper = "phase12-test-pepper-32chars-min!"
    platform_admin_key = "plat_admin_phase12_secret_001"
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url="sqlite+aiosqlite:///:memory:",
        redis_url=None,
        redis_required=False,
        discovery_enabled=False,
        require_gateway_api_key=True,
        require_admin_api_key=True,
        gateway_api_key_pepper=pepper,
        admin_api_key_hashes=[hash_api_key(platform_admin_key, pepper=pepper)],
        saas_session_secret="phase12-session-hmac-secret-key!",
        byok_encryption_key="phase12-byok-vault-master-key!!",
        zero_paid_api_policy=True,
        allow_paid_providers=False,
        max_monthly_spend_usd=0.0,
        rate_limit_global_rpm=rate_rpm,
        rate_limit_default_key_rpm=rate_rpm,
    )
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    return app, engine, factory, settings, platform_admin_key


async def _teardown_sqlite(engine, monkeypatch) -> None:
    monkeypatch.setattr(db_session_module, "_session_factory", None)
    monkeypatch.setattr(db_session_module, "_engine", None)
    await engine.dispose()


def test_secret_vault_encryption_tamper_and_log_redaction() -> None:
    """Verify SecretVault AES-256-GCM roundtrip, tamper detection, and log redaction."""
    vault = SecretVault("test-vault-master-secret-999")
    plaintext = "gsk_example_byok_secret_value_123456"
    envelope = vault.encrypt(plaintext)
    assert envelope.startswith("vault:v2:")
    assert plaintext not in envelope
    assert vault.decrypt(envelope) == plaintext

    # Any tampering fails AES-GCM authentication
    parts = envelope.split(":")
    tampered = ":".join(parts[:-1] + [("B" if not parts[-1].startswith("B") else "C") + parts[-1][1:]])
    with pytest.raises(ValueError):
        vault.decrypt(tampered)

    # Sensitive log redaction masks SaaS session tokens, BYOK vault envelopes, and auth headers
    sample = f"Authorization: Bearer usess_abc.def vault={envelope} api=Bearer API"
    redacted = redact_sensitive_text(sample)
    assert "usess_abc" not in redacted
    assert "vault:v2:" not in redacted
    assert "[REDACTED]" in redacted


async def test_saas_auth_lifecycle_logout_and_password_reset_honesty(monkeypatch) -> None:
    """Verify registration, login, revocable logout, duplicate guard, and honest reset status."""
    app, engine, _factory, _settings, _plat_key = await _setup_sqlite_saas_app(monkeypatch)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            reg = await client.post(
                "/saas/auth/register",
                json={
                    "email": "alice@alpha.ai",
                    "full_name": "Alice Alpha",
                    "password": "StrongPassword123!",
                    "organization_name": "Alpha Systems",
                },
            )
            assert reg.status_code == 201
            reg_data = reg.json()
            assert reg_data["access_token"].startswith("usess_")
            assert reg_data["email_verification_status"] == "pending_email_provider"
            assert reg_data["user"]["is_platform_admin"] is False
            assert reg_data["active_organization"]["role"] == "org_owner"

            # Duplicate email blocked
            dup = await client.post(
                "/saas/auth/register",
                json={
                    "email": "alice@alpha.ai",
                    "full_name": "Alice Two",
                    "password": "StrongPassword123!",
                },
            )
            assert dup.status_code == 409

            # Wrong password rejected
            bad_login = await client.post(
                "/saas/auth/login",
                json={"email": "alice@alpha.ai", "password": "WrongPassword!"},
            )
            assert bad_login.status_code == 401

            # Valid login + /me
            good_login = await client.post(
                "/saas/auth/login",
                json={"email": "alice@alpha.ai", "password": "StrongPassword123!"},
            )
            assert good_login.status_code == 200
            token = good_login.json()["access_token"]
            hdr = {"Authorization": f"Bearer {token}"}
            me = await client.get("/saas/auth/me", headers=hdr)
            assert me.status_code == 200
            assert me.json()["user"]["email"] == "alice@alpha.ai"

            # Logout revokes DB session immediately
            out = await client.post("/saas/auth/logout", headers=hdr)
            assert out.status_code == 200
            assert out.json()["revoked"] is True
            assert (await client.get("/saas/auth/me", headers=hdr)).status_code == 401

            # Password reset stays pending_email_provider without leaking secrets
            rst = await client.post(
                "/saas/auth/password-reset-request", json={"email": "alice@alpha.ai"}
            )
            assert rst.status_code == 200
            assert rst.json()["delivery_status"] == "pending_email_provider"
            assert rst.json()["reset_token_preview"] is None
    finally:
        await _teardown_sqlite(engine, monkeypatch)


async def test_cross_tenant_isolation_between_two_organizations(monkeypatch) -> None:
    """Ensure Organization A and Organization B are strictly isolated across keys, BYOK, policies, and requests."""
    app, engine, factory, _settings, _plat_key = await _setup_sqlite_saas_app(monkeypatch)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            reg_a = await client.post(
                "/saas/auth/register",
                json={
                    "email": "owner-a@org-a.com",
                    "full_name": "Owner A",
                    "password": "PasswordAlpha123!",
                    "organization_name": "Org Alpha",
                },
            )
            reg_b = await client.post(
                "/saas/auth/register",
                json={
                    "email": "owner-b@org-b.com",
                    "full_name": "Owner B",
                    "password": "PasswordBeta123!",
                    "organization_name": "Org Beta",
                },
            )
            assert reg_a.status_code == 201 and reg_b.status_code == 201

            tok_a = reg_a.json()["access_token"]
            org_a = reg_a.json()["active_organization"]["id"]
            tok_b = reg_b.json()["access_token"]
            org_b = reg_b.json()["active_organization"]["id"]
            hdr_a = {"Authorization": f"Bearer {tok_a}"}
            hdr_b = {"Authorization": f"Bearer {tok_b}"}

            # Org A issues virtual key, BYOK provider, and routing policy
            key_res = await client.post(
                f"/saas/orgs/{org_a}/api-keys",
                headers=hdr_a,
                json={"name": "alpha-service", "role": "gateway"},
            )
            assert key_res.status_code == 201
            key_a_id = key_res.json()["item"]["key_id"]
            raw_key_a = key_res.json()["api_key"]

            prov_res = await client.post(
                f"/saas/orgs/{org_a}/providers",
                headers=hdr_a,
                json={
                    "provider_slug": "groq",
                    "display_name": "Org A Groq BYOK",
                    "adapter_type": "openai_compatible",
                    "base_url": "https://api.groq.com/openai/v1",
                    "auth_required": True,
                    "credential": "gsk_tenant_alpha_byok_secret_7890",
                    "is_enabled": True,
                    "free_tier_eligible": True,
                    "requires_billing": False,
                    "allowed_models": ["llama-3.1-8b-instant"],
                },
            )
            assert prov_res.status_code == 200
            prov_body = prov_res.text
            assert "gsk_tenant_alpha_byok_secret_7890" not in prov_body
            assert "vault:v1:" not in prov_body
            assert prov_res.json()["credential_hint"] == "...7890"

            pol_res = await client.post(
                "/admin/routing-policies",
                headers=hdr_a,
                json={
                    "name": "alpha-default",
                    "model_pattern": "*",
                    "strategy": "priority",
                    "provider_priority": ["ollama"],
                    "fallback_models": ["qwen2.5:0.5b"],
                    "is_active": True,
                },
            )
            assert pol_res.status_code == 201
            pol_a_id = pol_res.json()["id"]

            # Seed one persisted request belonging strictly to Org A
            from datetime import datetime, timezone

            async with factory() as db:
                async with db.begin():
                    obs_repo = ObservabilityRepository(db)
                    now = datetime.now(timezone.utc)
                    await obs_repo.create_request_with_attempts(
                        request_id="req-alpha-isolated-1",
                        correlation_id="corr-alpha-1",
                        api_key_id=key_a_id,
                        organization_id=org_a,
                        requested_model="qwen2.5:0.5b",
                        selected_provider="ollama",
                        status="succeeded",
                        http_status_code=200,
                        requested_at=now,
                        completed_at=now,
                        total_duration_ms=42.0,
                        input_tokens=5,
                        output_tokens=7,
                        total_tokens=12,
                        usage_reported=True,
                        actual_cost_usd=0.0,
                        error_category=None,
                        sanitized_error_message=None,
                        retry_count=0,
                        fallback_triggered=False,
                        fallback_from_provider=None,
                        is_streaming=False,
                        attempts=[],
                    )

            # Org B attempts cross-tenant access -> ALL denied (403/404)
            assert (await client.get(f"/saas/orgs/{org_a}/api-keys", headers=hdr_b)).status_code == 403
            assert (await client.delete(f"/saas/orgs/{org_a}/api-keys/{key_a_id}", headers=hdr_b)).status_code == 403
            assert (await client.get(f"/saas/orgs/{org_a}/providers", headers=hdr_b)).status_code == 403
            assert (await client.get(f"/saas/orgs/{org_a}/settings", headers=hdr_b)).status_code == 403
            assert (await client.get(f"/saas/orgs/{org_a}/entitlements", headers=hdr_b)).status_code == 403
            assert (await client.get(f"/saas/orgs/{org_a}/audit-logs", headers=hdr_b)).status_code == 403

            # Spoofing X-Organization-ID header fails with 403 for both user session & API key
            assert (
                await client.get(
                    "/v1/requests",
                    headers={"Authorization": f"Bearer {tok_b}", "X-Organization-ID": org_a},
                )
            ).status_code == 403
            assert (
                await client.get(
                    "/v1/requests",
                    headers={"Authorization": f"Bearer {raw_key_a}", "X-Organization-ID": org_b},
                )
            ).status_code == 403

            # Org B observability & admin endpoints show ZERO Org A rows
            req_list_b = await client.get("/v1/requests", headers=hdr_b)
            assert req_list_b.status_code == 200
            assert req_list_b.json()["total"] == 0
            assert (await client.get("/v1/requests/req-alpha-isolated-1", headers=hdr_b)).status_code == 404
            assert (await client.get("/admin/api-keys", headers=hdr_b)).json()["total"] == 0
            assert (await client.get("/admin/routing-policies", headers=hdr_b)).json()["items"] == []
            assert (await client.put(f"/admin/routing-policies/{pol_a_id}", headers=hdr_b, json={
                "name": "hijack", "model_pattern": "*", "strategy": "priority", "provider_priority": ["ollama"], "fallback_models": [], "is_active": True
            })).status_code == 404

            # Org A key CAN see its own request
            req_list_a = await client.get(
                "/v1/requests", headers={"Authorization": f"Bearer {raw_key_a}"}
            )
            assert req_list_a.status_code == 200
            assert req_list_a.json()["total"] == 1
    finally:
        await _teardown_sqlite(engine, monkeypatch)


async def test_rbac_permissions_ssrf_zero_paid_and_platform_admin_separation(monkeypatch) -> None:
    """Verify invitations, RBAC role enforcement, BYOK SSRF/zero-paid checks, and platform admin boundary."""
    app, engine, _factory, _settings, plat_key = await _setup_sqlite_saas_app(monkeypatch)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            reg_owner = await client.post(
                "/saas/auth/register",
                json={
                    "email": "lead@acme.io",
                    "full_name": "Lead Owner",
                    "password": "OwnerPassword123!",
                    "organization_name": "Acme Corp",
                },
            )
            reg_analyst = await client.post(
                "/saas/auth/register",
                json={
                    "email": "analyst@acme.io",
                    "full_name": "Data Analyst",
                    "password": "AnalystPassword123!",
                    "organization_name": "Analyst Personal",
                },
            )
            owner_tok = reg_owner.json()["access_token"]
            owner_org = reg_owner.json()["active_organization"]["id"]
            analyst_tok = reg_analyst.json()["access_token"]
            hdr_owner = {"Authorization": f"Bearer {owner_tok}"}
            hdr_analyst = {"Authorization": f"Bearer {analyst_tok}"}

            # Owner invites analyst as read-only analyst role
            inv_res = await client.post(
                f"/saas/orgs/{owner_org}/invitations",
                headers=hdr_owner,
                json={"email": "analyst@acme.io", "role_slug": "analyst"},
            )
            assert inv_res.status_code == 201
            assert inv_res.json()["invitation"]["delivery_status"] == "pending_email_provider"
            inv_token = inv_res.json()["invitation_token_once"]

            # Analyst accepts invite and switches org
            acc_res = await client.post(
                "/saas/orgs/invitations/accept",
                headers=hdr_analyst,
                json={"token": inv_token},
            )
            assert acc_res.status_code == 200
            assert acc_res.json()["role"] == "analyst"

            # Analyst can read entitlements/settings in Acme Corp, cannot write keys/invites/plans
            hdr_analyst_acme = {**hdr_analyst, "X-Organization-ID": owner_org}
            assert (await client.get(f"/saas/orgs/{owner_org}/entitlements", headers=hdr_analyst_acme)).status_code == 200
            assert (await client.post(f"/saas/orgs/{owner_org}/api-keys", headers=hdr_analyst_acme, json={"name": "denied", "role": "gateway"})).status_code == 403
            assert (await client.post(f"/saas/orgs/{owner_org}/plan", headers=hdr_analyst_acme, json={"plan_slug": "starter"})).status_code == 403

            # Owner is tenant admin, NOT platform admin -> blocked from /platform/overview
            assert (await client.get("/platform/overview", headers=hdr_owner)).status_code == 403
            plat_res = await client.get(
                "/platform/overview", headers={"Authorization": f"Bearer {plat_key}"}
            )
            assert plat_res.status_code == 200
            assert plat_res.json()["total_organizations"] == 2
            assert plat_res.json()["zero_paid_api_policy"] is True

            # BYOK SSRF + Zero-Paid enforcement checks
            ssrf_res = await client.post(
                f"/saas/orgs/{owner_org}/providers",
                headers=hdr_owner,
                json={
                    "provider_slug": "bad-ssrf",
                    "display_name": "Bad SSRF",
                    "adapter_type": "openai_compatible",
                    "base_url": "http://169.254.169.254/latest/meta-data",
                    "auth_required": True,
                    "credential": "secret",
                    "is_enabled": True,
                    "free_tier_eligible": True,
                    "requires_billing": False,
                    "allowed_models": [],
                },
            )
            assert ssrf_res.status_code == 422

            paid_res = await client.post(
                f"/saas/orgs/{owner_org}/providers",
                headers=hdr_owner,
                json={
                    "provider_slug": "paid-openai",
                    "display_name": "Paid OpenAI",
                    "adapter_type": "openai_compatible",
                    "base_url": "https://api.openai.com/v1",
                    "auth_required": True,
                    "credential": "sk-paid-key-blocked",
                    "is_enabled": True,
                    "free_tier_eligible": False,
                    "requires_billing": True,
                    "allowed_models": ["gpt-4o"],
                },
            )
            assert paid_res.status_code == 403
    finally:
        await _teardown_sqlite(engine, monkeypatch)


async def test_plans_entitlements_quota_and_sandbox_invoices(monkeypatch) -> None:
    """Verify configurable plans, resource limits, zero_cost_sandbox switching, and idempotent invoices."""
    app, engine, _factory, _settings, _plat_key = await _setup_sqlite_saas_app(monkeypatch)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            reg = await client.post(
                "/saas/auth/register",
                json={
                    "email": "quota@acme.io",
                    "full_name": "Quota Owner",
                    "password": "PasswordQuota123!",
                    "organization_name": "Quota Org",
                },
            )
            hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}
            org_id = reg.json()["active_organization"]["id"]

            plans = (await client.get("/saas/plans")).json()
            assert {p["slug"] for p in plans} >= {"free", "starter", "pro", "team", "enterprise"}

            # Free plan allows max_api_keys=5
            for i in range(5):
                r = await client.post(
                    f"/saas/orgs/{org_id}/api-keys",
                    headers=hdr,
                    json={"name": f"k-{i}", "role": "gateway"},
                )
                assert r.status_code == 201
            blocked = await client.post(
                f"/saas/orgs/{org_id}/api-keys",
                headers=hdr,
                json={"name": "k-overflow", "role": "gateway"},
            )
            assert blocked.status_code == 403
            assert blocked.json()["error"]["code"] == "entitlement_limit_reached"

            # Upgrade in zero_cost_sandbox mode unlocks 6th key
            up = await client.post(
                f"/saas/orgs/{org_id}/plan",
                headers=hdr,
                json={"plan_slug": "starter"},
            )
            assert up.status_code == 200
            assert up.json()["billing_mode"] == "zero_cost_sandbox"
            assert up.json()["plan_slug"] == "starter"
            assert (
                await client.post(
                    f"/saas/orgs/{org_id}/api-keys",
                    headers=hdr,
                    json={"name": "k-6", "role": "gateway"},
                )
            ).status_code == 201

            # Idempotent $0.00 sandbox invoice generation
            inv1 = await client.post(
                f"/saas/orgs/{org_id}/invoices/sandbox",
                headers=hdr,
                json={"idempotency_key": "sbx-cycle-1"},
            )
            inv2 = await client.post(
                f"/saas/orgs/{org_id}/invoices/sandbox",
                headers=hdr,
                json={"idempotency_key": "sbx-cycle-1"},
            )
            assert inv1.status_code == 201
            assert inv1.json()["id"] == inv2.json()["id"]
            assert inv1.json()["is_sandbox"] is True
            assert inv1.json()["amount_usd"] == 0.0
    finally:
        await _teardown_sqlite(engine, monkeypatch)


async def test_gateway_execution_tenant_persistence_and_rate_limit_isolation(monkeypatch) -> None:
    """Verify end-to-end tenant request persistence & Redis-key-compatible rate-limit isolation (mocked local adapter)."""
    app, engine, factory, _settings, _plat_key = await _setup_sqlite_saas_app(
        monkeypatch, rate_rpm=10
    )

    class _MockAdapter(BaseExecutionAdapter):
        async def execute_chat(self, request: ProviderExecutionRequest) -> NormalizedCompletionResult:
            return NormalizedCompletionResult(
                provider="ollama",
                model=request.model_id,
                content=f"ok:{request.model_id}",
                finish_reason="stop",
                prompt_tokens=6,
                completion_tokens=4,
                total_tokens=10,
                usage_reported=True,
                actual_cost_usd=0.0,
                latency_ms=8.0,
            )

    try:
        async with factory() as db:
            async with db.begin():
                p = ProviderRecord(
                    slug="ollama",
                    display_name="Local Ollama",
                    provider_type="local",
                    adapter_type=AdapterType.OLLAMA.value,
                    protocol=ProtocolType.OLLAMA_REST.value,
                    base_url="http://127.0.0.1:11434",
                    auth_required=False,
                    free_tier_eligible=True,
                    requires_billing=False,
                    is_enabled=True,
                    adapter_validated=True,
                    status="available",
                )
                db.add(p)
                await db.flush()
                db.add(
                    ModelRecord(
                        provider_id=p.id,
                        model_id="qwen2.5:0.5b",
                        display_name="Qwen 2.5 0.5B",
                        is_available=True,
                        verification_status="available",
                        capabilities={"chat": True},
                    )
                )

        from app.api.v1.chat import get_chat_service
        from app.services.chat_service import ChatCompletionService

        fake_redis = _InMemoryRateRedis()
        test_gateway = GatewayService(
            adapter_factory=lambda target, s: _MockAdapter(),
            rate_limiter=DistributedRateLimiter(client=fake_redis),  # type: ignore[arg-type]
        )
        app.dependency_overrides[get_chat_service] = lambda: ChatCompletionService(test_gateway)

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            reg_a = await client.post(
                "/saas/auth/register",
                json={
                    "email": "exec-a@acme.io",
                    "full_name": "Exec A",
                    "password": "ExecPassword123!",
                    "organization_name": "Exec Org A",
                },
            )
            reg_b = await client.post(
                "/saas/auth/register",
                json={
                    "email": "exec-b@beta.io",
                    "full_name": "Exec B",
                    "password": "ExecPassword123!",
                    "organization_name": "Exec Org B",
                },
            )
            tok_a = reg_a.json()["access_token"]
            org_a = reg_a.json()["active_organization"]["id"]
            tok_b = reg_b.json()["access_token"]
            org_b = reg_b.json()["active_organization"]["id"]

            key_a = (
                await client.post(
                    f"/saas/orgs/{org_a}/api-keys",
                    headers={"Authorization": f"Bearer {tok_a}"},
                    json={"name": "k-a", "role": "gateway", "rpm_limit": 1},
                )
            ).json()["api_key"]
            key_b = (
                await client.post(
                    f"/saas/orgs/{org_b}/api-keys",
                    headers={"Authorization": f"Bearer {tok_b}"},
                    json={"name": "k-b", "role": "gateway", "rpm_limit": 2},
                )
            ).json()["api_key"]

            # Org A sends 1st completion -> 200; 2nd exceeds Org A's rpm_limit=1 -> 429
            r1 = await client.post(
                "/v1/chat/completions",
                headers={"Authorization": f"Bearer {key_a}"},
                json={
                    "model": "qwen2.5:0.5b",
                    "messages": [{"role": "user", "content": "hello"}],
                },
            )
            assert r1.status_code == 200
            r2 = await client.post(
                "/v1/chat/completions",
                headers={"Authorization": f"Bearer {key_a}"},
                json={
                    "model": "qwen2.5:0.5b",
                    "messages": [{"role": "user", "content": "hello again"}],
                },
            )
            assert r2.status_code == 429

            # Org B still succeeds (200 OK) because rate limit keys are tenant-isolated!
            r3 = await client.post(
                "/v1/chat/completions",
                headers={"Authorization": f"Bearer {key_b}"},
                json={
                    "model": "qwen2.5:0.5b",
                    "messages": [{"role": "user", "content": "org beta request"}],
                },
            )
            assert r3.status_code == 200

            async with factory() as db:
                rows_a = (
                    await db.execute(
                        select(GatewayRequest).where(GatewayRequest.organization_id == org_a)
                    )
                ).scalars().all()
                rows_b = (
                    await db.execute(
                        select(GatewayRequest).where(GatewayRequest.organization_id == org_b)
                    )
                ).scalars().all()
                assert len(rows_a) == 2
                assert len(rows_b) == 1

            # Verify rate limiter key scope prefixes in fake_redis isolate Org A and Org B
            assert any(f"gw:rl:org:{org_a}:" in k for k in fake_redis.kv)
            assert any(f"gw:rl:org:{org_b}:" in k for k in fake_redis.kv)
    finally:
        await _teardown_sqlite(engine, monkeypatch)
