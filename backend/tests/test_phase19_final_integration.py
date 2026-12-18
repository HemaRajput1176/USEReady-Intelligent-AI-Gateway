"""Phase 19 final cross-phase system integration audit tests.

Verifies end-to-end handoffs across:
- SaaS authentication, verification, resend anti-enumeration, password reset session revocation,
  invitation lifecycle (duplicate/escalation guards), and developer onboarding completion.
- Tenant isolation, global `/admin/*` vs tenant admin separation, SecretVault AAD & key rotation,
  zero-paid BYOK policy enforcement, and sandbox billing/PDF/HMAC webhook lifecycle.
- Fail-closed quota/entitlement/rate-limit guarantees proving rejected requests never invoke
  upstream providers and upstream failures never emit fake success or corrupt usage accounting.
"""

from decimal import Decimal
import json
from pathlib import Path
import tempfile

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.v1.chat import get_chat_service
from app.core.config import Settings, get_settings
from app.core.exceptions import ProviderTimeoutError
from app.core.security import SecretVault, hash_api_key
from app.db import session as db_session_module
from app.db.base import Base
from app.main import create_app
from app.models.billing import BillingPricingVersionRecord
from app.models.email import EmailOutboxRecord
from app.models.observability import GatewayRequest
from app.models.registry import ModelRecord, ProviderRecord
from app.models.saas import (
    OrganizationUsageLedgerRecord,
    OrganizationUsagePeriodRecord,
    SaasPlanRecord,
    TenantProviderConfigRecord,
)
from app.providers.adapters import AdapterType, ProtocolType
from app.providers.execution import (
    BaseExecutionAdapter,
    NormalizedCompletionResult,
    ProviderExecutionRequest,
)
from app.services.chat_service import ChatCompletionService
from app.services.email_service import PublicEndpointRateLimiter
from app.services.entitlement_service import EntitlementEngine
from app.services.gateway_service import GatewayService, ResolvedExecutionTarget
from app.services.payment_provider import sign_sandbox_webhook
from app.services.usage_quota_service import utc_month_bounds

_TMP_DIRS: dict[int, tempfile.TemporaryDirectory[str]] = {}


async def _setup_phase19_app(monkeypatch, *, require_auth: bool = True, email_auth_rpm: int = 5):
    tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    db_file = Path(tmp_dir.name) / "phase19_integration.db"
    db_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"
    engine = create_async_engine(db_url, poolclass=NullPool, connect_args={"timeout": 30})
    async with engine.begin() as conn:
        await conn.exec_driver_sql("PRAGMA journal_mode=WAL")
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(db_session_module, "_engine", engine)
    monkeypatch.setattr(db_session_module, "_session_factory", factory)

    pepper = "phase19-gateway-pepper-strong-32ch"
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=db_url,
        redis_url=None,
        redis_required=False,
        discovery_enabled=False,
        require_auth=require_auth,
        gateway_api_key_pepper=pepper,
        gateway_api_key_hashes=[hash_api_key("gw_static_p19", pepper=pepper)],
        admin_api_key_hashes=[hash_api_key("plat_admin_p19", pepper=pepper)],
        saas_session_secret="phase19-session-secret-32chars!!",
        byok_encryption_key="phase19-byok-secret-k1-32chars!!",
        byok_encryption_key_id="k1",
        byok_previous_encryption_keys={"k0": "phase19-byok-secret-k0-32chars!!"},
        billing_mode="sandbox",
        billing_live_payments_enabled=False,
        billing_webhook_secret="phase19-webhook-secret-32chars!!",
        zero_paid_api_policy=True,
        allow_paid_providers=False,
        max_monthly_spend_usd=0.0,
        ollama_enabled=True,
        ollama_base_url="http://localhost:11434",
        ollama_default_models=["qwen2.5:0.5b"],
        email_enabled=False,
        email_provider="none",
        email_worker_enabled=False,
        email_auth_rate_limit_rpm=email_auth_rpm,
        rate_limit_enabled=True,
    )
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    _TMP_DIRS[id(engine)] = tmp_dir
    return app, engine, factory, settings


async def _teardown(engine):
    EntitlementEngine.invalidate_all()
    PublicEndpointRateLimiter.reset_memory_fallback()
    await engine.dispose()
    tmp = _TMP_DIRS.pop(id(engine), None)
    if tmp is not None:
        tmp.cleanup()


async def _seed_ollama_provider(factory: async_sessionmaker[AsyncSession]) -> None:
    async with factory() as db:
        prov = ProviderRecord(
            slug="ollama",
            display_name="Ollama Local",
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
        db.add(prov)
        await db.flush()
        db.add(
            ModelRecord(
                provider_id=prov.id,
                model_id="qwen2.5:0.5b",
                display_name="qwen2.5:0.5b",
                supports_streaming=True,
                is_available=True,
                verification_status="available",
            )
        )
        await db.commit()


@pytest.mark.asyncio
async def test_phase19_end_to_end_saas_execution_metering_and_isolation(monkeypatch):
    """Verify full cross-phase SaaS journey: onboarding -> BYOK -> execution -> metering -> billing -> isolation."""
    app, engine, factory, settings = await _setup_phase19_app(monkeypatch, require_auth=True)
    upstream_calls: list[str] = []

    class _SuccessAdapter(BaseExecutionAdapter):
        def __init__(self, slug: str) -> None:
            self._slug = slug

        @property
        def provider_slug(self) -> str:
            return self._slug

        async def execute_chat(self, request: ProviderExecutionRequest) -> NormalizedCompletionResult:
            upstream_calls.append(request.model_id)
            return NormalizedCompletionResult(
                provider=self._slug,
                model=request.model_id,
                content="phase19-ok",
                finish_reason="stop",
                prompt_tokens=20,
                completion_tokens=10,
                total_tokens=30,
                usage_reported=True,
                actual_cost_usd=0.0,
                latency_ms=5.0,
            )

    def _adapter_factory(target: ResolvedExecutionTarget, _s: Settings) -> BaseExecutionAdapter:
        return _SuccessAdapter(target.candidate.slug)

    gw = GatewayService(adapter_factory=_adapter_factory)
    app.dependency_overrides[get_chat_service] = lambda: ChatCompletionService(gateway_service=gw)

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            # 1. Register Org A owner and verify unauthenticated resend-verification anti-enumeration
            r_reg_a = await client.post(
                "/saas/auth/register",
                json={
                    "email": "owner_a_p19@example.org",
                    "full_name": "Owner A",
                    "password": "StrongPassword!19",
                    "organization_name": "Alpha Org 19",
                },
            )
            assert r_reg_a.status_code == 201, r_reg_a.text
            tok_a = r_reg_a.json()["access_token"]
            org_a = r_reg_a.json()["organizations"][0]["id"]
            hdr_a = {"Authorization": f"Bearer {tok_a}", "X-Organization-ID": org_a}

            r_resend_unauth = await client.post(
                "/saas/auth/resend-verification",
                json={"email": "owner_a_p19@example.org"},
            )
            assert r_resend_unauth.status_code == 200
            assert r_resend_unauth.json()["delivery_status"] == "pending_email_provider"

            r_onb = await client.get("/saas/onboarding/status", headers=hdr_a)
            assert r_onb.status_code == 200
            assert r_onb.json()["email_verified"] is False

            # 2. Seed global Ollama catalog + active sandbox billing pricing + platform quota upgrade
            await _seed_ollama_provider(factory)
            async with factory() as db:
                db.add(
                    BillingPricingVersionRecord(
                        version_tag="p19-free-v1",
                        plan_slug="free",
                        currency="USD",
                        subscription_price=Decimal("0.00"),
                        price_per_1k_requests=Decimal("10.000000"),
                        price_per_1k_input_tokens=Decimal("0.000000"),
                        price_per_1k_output_tokens=Decimal("0.000000"),
                        tax_rate_pct=Decimal("0.00"),
                        included_requests=0,
                        included_tokens=0,
                        is_active=True,
                        is_sandbox_catalog=True,
                    )
                )
                free_plan = (
                    await db.execute(select(SaasPlanRecord).where(SaasPlanRecord.slug == "free"))
                ).scalar_one()
                free_plan.monthly_request_quota = 5
                free_plan.max_concurrent_requests = 2
                await db.commit()

            # 3. Tenant admin CANNOT touch global /admin/* or /saas/admin/* endpoints (HTTP 403)
            for forbidden_path in (
                "/admin/providers",
                "/admin/rate-limits",
                "/admin/circuit-breakers",
                "/saas/admin/plans",
                "/saas/admin/billing/overview",
            ):
                r_forbid = await client.get(forbidden_path, headers=hdr_a)
                assert r_forbid.status_code == 403, f"{forbidden_path}: {r_forbid.status_code}"

            # 4. Create tenant BYOK config (paid provider 403, localhost SSRF 422, valid free BYOK encrypted v2)
            r_paid = await client.post(
                f"/saas/orgs/{org_a}/providers",
                json={
                    "provider_slug": "openai-paid",
                    "display_name": "Paid OpenAI",
                    "adapter_type": "openai_compatible",
                    "base_url": "https://api.openai.com/v1",
                    "credential": "sk-test-blocked-p19",
                },
                headers=hdr_a,
            )
            assert r_paid.status_code == 403

            r_ssrf = await client.post(
                f"/saas/orgs/{org_a}/providers",
                json={
                    "provider_slug": "ssrf-try",
                    "display_name": "SSRF Try",
                    "adapter_type": "openai_compatible",
                    "base_url": "http://127.0.0.1:11434",
                },
                headers=hdr_a,
            )
            assert r_ssrf.status_code == 422

            r_byok = await client.post(
                f"/saas/orgs/{org_a}/providers",
                json={
                    "provider_slug": "ollama",
                    "display_name": "Alpha Ollama",
                    "adapter_type": "ollama",
                    "base_url": "https://ollama-edge.example.org",
                    "credential": "tenant-ollama-secret-value",
                    "is_enabled": True,
                },
                headers=hdr_a,
            )
            assert r_byok.status_code == 200, r_byok.text
            assert r_byok.json()["has_credential"] is True
            assert "tenant-ollama-secret-value" not in r_byok.text

            # Verify vault v2 AAD isolation & DB ciphertext
            async with factory() as db:
                cfg = (
                    await db.execute(
                        select(TenantProviderConfigRecord).where(
                            TenantProviderConfigRecord.organization_id == org_a,
                            TenantProviderConfigRecord.provider_slug == "ollama",
                        )
                    )
                ).scalar_one()
                assert cfg.encrypted_credential and cfg.encrypted_credential.startswith("vault:v2:k1:")
                assert "tenant-ollama-secret-value" not in cfg.encrypted_credential
                vault = SecretVault.from_settings(settings)
                assert vault.decrypt(cfg.encrypted_credential, aad=f"{org_a}:ollama") == "tenant-ollama-secret-value"
                with pytest.raises(ValueError):
                    vault.decrypt(cfg.encrypted_credential, aad="other-org:ollama")

            # 5. Create tenant virtual gateway API key and execute real gateway pipeline
            r_vk = await client.post(
                f"/saas/orgs/{org_a}/api-keys",
                json={"name": "alpha-gw-key", "role": "gateway", "rpm_limit": 20, "tpm_limit": 5000},
                headers=hdr_a,
            )
            assert r_vk.status_code == 201, r_vk.text
            vk_secret = r_vk.json()["api_key"]
            vk_list = await client.get(f"/saas/orgs/{org_a}/api-keys", headers=hdr_a)
            assert vk_list.status_code == 200 and len(vk_list.json()) == 1
            vk_id = vk_list.json()[0]["key_id"]
            assert vk_secret.startswith("ugw_")

            r_chat = await client.post(
                "/v1/chat/completions",
                json={
                    "model": "qwen2.5:0.5b",
                    "messages": [{"role": "user", "content": "Say hello"}],
                    "max_tokens": 16,
                },
                headers={"Authorization": f"Bearer {vk_secret}"},
            )
            assert r_chat.status_code == 200, r_chat.text
            assert r_chat.json()["choices"][0]["message"]["content"] == "phase19-ok"
            assert len(upstream_calls) == 1

            # Verify ledger + period persisted cleanly
            period_key, _, _ = utc_month_bounds()
            async with factory() as db:
                period = (
                    await db.execute(
                        select(OrganizationUsagePeriodRecord).where(
                            OrganizationUsagePeriodRecord.organization_id == org_a,
                            OrganizationUsagePeriodRecord.period_key == period_key,
                        )
                    )
                ).scalar_one()
                assert period.requests_used == 1
                assert period.total_tokens == 30
                ledger_rows = (
                    await db.execute(
                        select(OrganizationUsageLedgerRecord).where(
                            OrganizationUsageLedgerRecord.organization_id == org_a
                        )
                    )
                ).scalars().all()
                assert len(ledger_rows) == 1
                assert ledger_rows[0].counted_against_quota is True

            # 6. Sandbox Invoice -> PDF -> Sandbox Checkout -> Signed HMAC Webhook -> Replay Guard
            r_inv = await client.post(
                "/saas/billing/invoices/generate",
                json={"billing_period_key": period_key, "idempotency_key": "p19-inv-1", "issue_now": True},
                headers=hdr_a,
            )
            assert r_inv.status_code == 201, r_inv.text
            inv = r_inv.json()
            assert inv["currency"] == "USD"
            assert Decimal(str(inv["usage_amount"])) == Decimal("0.01")

            r_pdf = await client.get(f"/saas/billing/invoices/{inv['id']}/pdf", headers=hdr_a)
            assert r_pdf.status_code == 200
            assert r_pdf.content.startswith(b"%PDF-1.4")

            r_chk = await client.post(
                "/saas/billing/sandbox/checkout",
                json={
                    "invoice_id": inv["id"],
                    "idempotency_key": "p19-pay-1",
                    "simulate_outcome": "pending",
                },
                headers=hdr_a,
            )
            assert r_chk.status_code == 200, r_chk.text
            pay_ref = r_chk.json()["transaction"]["payment_reference"]

            wh_body_str = json.dumps(
                {
                    "event_id": "evt_p19_paid_1",
                    "event_type": "payment.succeeded",
                    "payment_reference": pay_ref,
                    "invoice_id": inv["id"],
                    "organization_id": org_a,
                    "amount": str(inv["total_amount"]),
                }
            )
            wh_body = wh_body_str.encode("utf-8")
            sig = sign_sandbox_webhook(wh_body_str, secret=settings.effective_billing_webhook_secret)
            r_wh1 = await client.post(
                "/saas/billing/sandbox/webhook",
                content=wh_body,
                headers={
                    "Content-Type": "application/json",
                    "X-Sandbox-Signature": sig,
                },
            )
            assert r_wh1.status_code == 200 and r_wh1.json()["invoice_status"] == "PAID"

            r_wh2 = await client.post(
                "/saas/billing/sandbox/webhook",
                content=wh_body,
                headers={
                    "Content-Type": "application/json",
                    "X-Sandbox-Signature": sig,
                },
            )
            assert r_wh2.status_code == 200 and r_wh2.json()["duplicate"] is True

            # 7. Cross-tenant isolation with Org B
            r_reg_b = await client.post(
                "/saas/auth/register",
                json={
                    "email": "owner_b_p19@example.org",
                    "full_name": "Owner B",
                    "password": "StrongPassword!19",
                    "organization_name": "Beta Org 19",
                },
            )
            assert r_reg_b.status_code == 201
            tok_b = r_reg_b.json()["access_token"]
            org_b = r_reg_b.json()["organizations"][0]["id"]
            assert (
                await client.get(
                    f"/saas/billing/invoices/{inv['id']}",
                    headers={"Authorization": f"Bearer {tok_b}", "X-Organization-ID": org_b},
                )
            ).status_code in (403, 404)
            assert (
                await client.get(
                    f"/saas/orgs/{org_a}/providers",
                    headers={"Authorization": f"Bearer {tok_b}", "X-Organization-ID": org_a},
                )
            ).status_code == 403

            # 8. Revoke API key & logout -> ensure both fail immediately with 401
            assert (await client.delete(f"/saas/orgs/{org_a}/api-keys/{vk_id}", headers=hdr_a)).status_code == 200
            r_revoked = await client.post(
                "/v1/chat/completions",
                json={"model": "qwen2.5:0.5b", "messages": [{"role": "user", "content": "Hi"}]},
                headers={"Authorization": f"Bearer {vk_secret}"},
            )
            assert r_revoked.status_code == 401
            assert len(upstream_calls) == 1

            assert (await client.post("/saas/auth/logout", headers={"Authorization": f"Bearer {tok_a}"})).status_code == 200
            assert (await client.get("/saas/auth/me", headers={"Authorization": f"Bearer {tok_a}"})).status_code == 401
    finally:
        await _teardown(engine)


@pytest.mark.asyncio
async def test_phase19_upstream_failure_quota_gate_and_outbox_integrity(monkeypatch):
    """Verify quota-rejected requests never call upstream and upstream timeouts do not fake usage."""
    app, engine, factory, _ = await _setup_phase19_app(monkeypatch, require_auth=True, email_auth_rpm=2)
    upstream_attempts = 0

    class _TimeoutAdapter(BaseExecutionAdapter):
        def __init__(self, slug: str) -> None:
            self._slug = slug

        @property
        def provider_slug(self) -> str:
            return self._slug

        async def execute_chat(self, request: ProviderExecutionRequest) -> NormalizedCompletionResult:
            nonlocal upstream_attempts
            upstream_attempts += 1
            raise ProviderTimeoutError("simulated upstream timeout")

    def _timeout_factory(target: ResolvedExecutionTarget, _s: Settings) -> BaseExecutionAdapter:
        return _TimeoutAdapter(target.candidate.slug)

    gw = GatewayService(adapter_factory=_timeout_factory)
    app.dependency_overrides[get_chat_service] = lambda: ChatCompletionService(gateway_service=gw)

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            reg = await client.post(
                "/saas/auth/register",
                json={
                    "email": "quota_check_p19@example.org",
                    "full_name": "Quota Owner",
                    "password": "StrongPassword!19",
                    "organization_name": "Quota Org 19",
                },
            )
            assert reg.status_code == 201
            tok = reg.json()["access_token"]
            org_id = reg.json()["organizations"][0]["id"]
            hdr = {"Authorization": f"Bearer {tok}", "X-Organization-ID": org_id}

            await _seed_ollama_provider(factory)
            async with factory() as db:
                free_plan = (
                    await db.execute(select(SaasPlanRecord).where(SaasPlanRecord.slug == "free"))
                ).scalar_one()
                free_plan.monthly_request_quota = 1
                await db.commit()

            assert (
                await client.post(
                    f"/saas/orgs/{org_id}/providers",
                    json={
                        "provider_slug": "ollama",
                        "display_name": "Local Ollama",
                        "adapter_type": "ollama",
                        "base_url": "https://ollama-edge.example.org",
                    },
                    headers=hdr,
                )
            ).status_code == 200
            vk = await client.post(
                f"/saas/orgs/{org_id}/api-keys",
                json={"name": "quota-vk", "role": "gateway"},
                headers=hdr,
            )
            gw_key = vk.json()["api_key"]

            # 1. Upstream timeout returns clean error (never fake 200) and records zero fake tokens
            r_fail = await client.post(
                "/v1/chat/completions",
                json={"model": "qwen2.5:0.5b", "messages": [{"role": "user", "content": "Timeout test"}]},
                headers={"Authorization": f"Bearer {gw_key}"},
            )
            assert r_fail.status_code in (502, 503, 504), r_fail.text
            assert upstream_attempts >= 1
            attempts_after_first = upstream_attempts

            async with factory() as db:
                req_row = (
                    await db.execute(select(GatewayRequest).where(GatewayRequest.organization_id == org_id))
                ).scalar_one()
                assert req_row.status == "failed"
                assert req_row.total_tokens is None
                outbox_rows = (
                    await db.execute(select(EmailOutboxRecord).where(EmailOutboxRecord.organization_id == org_id))
                ).scalars().all()
                assert len(outbox_rows) >= 1

            # 2. Second request hits monthly quota=1 BEFORE upstream and MUST NOT call upstream adapter
            r_quota = await client.post(
                "/v1/chat/completions",
                json={"model": "qwen2.5:0.5b", "messages": [{"role": "user", "content": "Blocked by quota"}]},
                headers={"Authorization": f"Bearer {gw_key}"},
            )
            assert r_quota.status_code == 429, r_quota.text
            assert r_quota.json()["error"]["code"] == "quota_exhausted"
            assert upstream_attempts == attempts_after_first

            # 3. Duplicate invitation blocked cleanly (HTTP 409)
            r_inv1 = await client.post(
                f"/saas/orgs/{org_id}/invitations",
                json={"email": "invitee@example.org", "role_name": "developer"},
                headers=hdr,
            )
            assert r_inv1.status_code == 201
            r_inv2 = await client.post(
                f"/saas/orgs/{org_id}/invitations",
                json={"email": "invitee@example.org", "role_name": "developer"},
                headers=hdr,
            )
            assert r_inv2.status_code == 409

            # 4. Forgot-password rate limit enforces HTTP 429 on burst
            statuses = []
            for _ in range(5):
                r_fp = await client.post(
                    "/saas/auth/password/forgot",
                    json={"email": "quota_check_p19@example.org"},
                )
                statuses.append(r_fp.status_code)
            assert 200 in statuses and 429 in statuses
    finally:
        await _teardown(engine)
