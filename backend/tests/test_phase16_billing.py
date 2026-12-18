"""Phase 16 tests: versioned pricing, Decimal usage metering, PDF invoices, sandbox checkout, webhooks, lifecycle, RBAC, and zero-paid enforcement."""

from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import tempfile

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import Settings, get_settings
from app.core.exceptions import BudgetRestrictionError
from app.core.security import hash_api_key
from app.db import session as db_session_module
from app.db.base import Base
from app.main import create_app
from app.models.audit import AdminAuditLog
from app.models.email import EmailOutboxRecord
from app.models.saas import OrganizationUsageLedgerRecord
from app.services.entitlement_service import EntitlementEngine
from app.services.payment_provider import (
    DisabledLivePaymentProvider,
    PaymentInitiationRequest,
    sign_sandbox_webhook,
)
from app.services.usage_quota_service import utc_month_bounds

_TMP_DIRS: dict[int, tempfile.TemporaryDirectory[str]] = {}


async def _setup_app(monkeypatch):
    tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    db_file = Path(tmp_dir.name) / "phase16_test.db"
    db_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"
    engine = create_async_engine(db_url, poolclass=NullPool, connect_args={"timeout": 30})
    async with engine.begin() as conn:
        await conn.exec_driver_sql("PRAGMA journal_mode=WAL")
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(db_session_module, "_engine", engine)
    monkeypatch.setattr(db_session_module, "_session_factory", factory)

    pepper = "phase16-pepper-strong-32chars-xyz"
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=db_url,
        redis_url=None,
        redis_required=False,
        discovery_enabled=False,
        require_gateway_api_key=True,
        require_admin_api_key=True,
        gateway_api_key_pepper=pepper,
        admin_api_key_hashes=[hash_api_key("plat_admin_16", pepper=pepper)],
        saas_session_secret="phase16-session-secret-32chars!!",
        byok_encryption_key="phase16-byok-secret-32chars-key!!",
        zero_paid_api_policy=True,
        allow_paid_providers=False,
        max_monthly_spend_usd=0.0,
        app_public_url="http://127.0.0.1:3000",
        email_enabled=False,
        email_provider="none",
        email_worker_enabled=False,
        billing_mode="sandbox",
        billing_live_payments_enabled=False,
        billing_webhook_secret="phase16-webhook-secret-32chars!!",
        billing_default_currency="USD",
        billing_default_tax_rate_pct="0.00",
    )
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    _TMP_DIRS[id(engine)] = tmp_dir
    return app, engine, factory, settings


async def _teardown_app(engine):
    EntitlementEngine.invalidate_all()
    await engine.dispose()
    tmp = _TMP_DIRS.pop(id(engine), None)
    if tmp is not None:
        tmp.cleanup()


async def _register_org(client: httpx.AsyncClient, email: str, org_name: str):
    resp = await client.post(
        "/saas/auth/register",
        json={
            "email": email,
            "full_name": "Phase16 Owner",
            "password": "StrongPassword!123",
            "organization_name": org_name,
        },
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    return {
        "token": data["access_token"],
        "org_id": data["organizations"][0]["id"],
        "user_id": data["user"]["id"],
    }


@pytest.mark.asyncio
async def test_phase16_missing_pricing_and_decimal_usage_calculation(monkeypatch):
    app, engine, factory, settings = await _setup_app(monkeypatch)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            acct = await _register_org(client, "meter@example.com", "Meter Org")
            headers = {
                "Authorization": f"Bearer {acct['token']}",
                "X-Organization-ID": acct["org_id"],
            }
            admin_headers = {"Authorization": "Bearer plat_admin_16"}

            # 1. With no pricing version configured, preview must refuse to invent charges
            period_key, _, _ = utc_month_bounds(datetime.now(timezone.utc))
            prev_unconfigured = await client.get(
                f"/saas/billing/usage-preview?period_key={period_key}", headers=headers
            )
            assert prev_unconfigured.status_code == 200
            prev_body = prev_unconfigured.json()
            assert prev_body["pricing_available"] is False
            assert prev_body["total_amount"] is None
            assert prev_body["charges_unavailable_reason"] is not None

            gen_fail = await client.post(
                "/saas/billing/invoices/generate",
                json={"period_key": period_key},
                headers=headers,
            )
            assert gen_fail.status_code == 400
            assert gen_fail.json()["error"]["code"] == "pricing_unavailable"

            # 2. Seed authoritative ledger rows: 2 reported + 1 unreported token row
            async with factory() as db:
                db.add_all(
                    [
                        OrganizationUsageLedgerRecord(
                            organization_id=acct["org_id"],
                            request_id="req-p16-1",
                            period_key=period_key,
                            provider="groq",
                            model="llama-3.1-8b-instant",
                            request_status="succeeded",
                            execution_outcome="succeeded",
                            input_tokens=1500,
                            output_tokens=500,
                            total_tokens=2000,
                            usage_reported=True,
                            counted_against_quota=True,
                        ),
                        OrganizationUsageLedgerRecord(
                            organization_id=acct["org_id"],
                            request_id="req-p16-2",
                            period_key=period_key,
                            provider="ollama",
                            model="qwen2.5:0.5b",
                            request_status="succeeded",
                            execution_outcome="succeeded",
                            input_tokens=1000,
                            output_tokens=500,
                            total_tokens=1500,
                            usage_reported=True,
                            counted_against_quota=True,
                        ),
                        OrganizationUsageLedgerRecord(
                            organization_id=acct["org_id"],
                            request_id="req-p16-3",
                            period_key=period_key,
                            provider="ollama",
                            model="qwen2.5:0.5b",
                            request_status="succeeded",
                            execution_outcome="succeeded",
                            input_tokens=None,
                            output_tokens=None,
                            total_tokens=None,
                            usage_reported=False,
                            counted_against_quota=True,
                        ),
                    ]
                )
                await db.commit()

            # 3. Admin creates explicit sandbox pricing version for free tier with model-level rates
            pv_resp = await client.post(
                "/saas/admin/billing/pricing-versions",
                json={
                    "version_tag": "free-v2026-12",
                    "plan_slug": "free",
                    "currency": "USD",
                    "subscription_price": "10.00",
                    "included_requests": 1,
                    "included_tokens": 500,
                    "price_per_1k_requests": "2.000000",
                    "price_per_1k_input_tokens": "0.100000",
                    "price_per_1k_output_tokens": "0.200000",
                    "tax_rate_pct": "10.00",
                    "provider_model_rates": {
                        "groq:llama-3.1-8b-instant": {
                            "input_per_1k": "0.500000",
                            "output_per_1k": "1.000000",
                        },
                        "ollama:qwen2.5:0.5b": {
                            "input_per_1k": "0.000000",
                            "output_per_1k": "0.000000",
                        },
                    },
                },
                headers=admin_headers,
            )
            assert pv_resp.status_code == 201, pv_resp.text

            # 4. Verify Decimal math & unreported exclusion
            calc_resp = await client.get(
                f"/saas/billing/usage-preview?period_key={period_key}", headers=headers
            )
            assert calc_resp.status_code == 200, calc_resp.text
            calc = calc_resp.json()
            assert calc["pricing_available"] is True
            assert calc["pricing_version_tag"] == "free-v2026-12"
            assert calc["total_requests"] == 3
            assert calc["included_requests"] == 1
            assert calc["billable_requests"] == 2
            assert calc["reported_input_tokens"] == 2500
            assert calc["reported_output_tokens"] == 1000
            assert calc["total_reported_tokens"] == 3500
            assert calc["included_tokens"] == 500
            assert calc["billable_tokens"] == 3000
            assert calc["unavailable_token_requests"] == 1
            # Usage charge breakdown with Decimal exactness & proportional included_tokens=500 allowance (3000/3500 billable ratio):
            # request overage: 2 / 1000 * 2.00 = 0.0040
            # groq override: ((1500*6/7)/1000 * 0.5) + ((500*6/7)/1000 * 1.0) = 1.0714
            # ollama override: 0.00
            # usage_subtotal = 1.0754 -> 1.08; sub = 10.00; tax 10% of 11.08 = 1.108 -> 1.11; total = 12.19
            assert Decimal(calc["subscription_amount"]) == Decimal("10.00")
            assert Decimal(calc["usage_amount"]) == Decimal("1.08")
            assert Decimal(calc["tax_amount"]) == Decimal("1.11")
            assert Decimal(calc["total_amount"]) == Decimal("12.19")
    finally:
        await _teardown_app(engine)


@pytest.mark.asyncio
async def test_phase16_invoice_pdf_adjustments_checkout_webhooks_and_immutability(monkeypatch):
    app, engine, factory, settings = await _setup_app(monkeypatch)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            acct = await _register_org(client, "invoice@example.com", "Invoice Org")
            headers = {
                "Authorization": f"Bearer {acct['token']}",
                "X-Organization-ID": acct["org_id"],
            }
            admin_headers = {"Authorization": "Bearer plat_admin_16"}

            # Configure pricing for starter and upgrade org to starter
            await client.post(
                "/saas/admin/billing/pricing-versions",
                json={
                    "version_tag": "starter-v1",
                    "plan_slug": "starter",
                    "currency": "USD",
                    "subscription_price": "29.00",
                    "included_requests": 1000,
                    "included_tokens": 100000,
                    "price_per_1k_requests": "0.500000",
                    "price_per_1k_input_tokens": "0.050000",
                    "price_per_1k_output_tokens": "0.100000",
                    "tax_rate_pct": "10.00",
                },
                headers=admin_headers,
            )

            up_resp = await client.post(
                "/saas/billing/subscription/upgrade",
                json={"plan_slug": "starter", "reason": "Upgrade test"},
                headers=headers,
            )
            assert up_resp.status_code == 200, up_resp.text
            assert up_resp.json()["plan_slug"] == "starter"

            # Generate invoice with idempotency key
            gen1 = await client.post(
                "/saas/billing/invoices/generate",
                json={"idempotency_key": "inv-idemp-1", "issue_immediately": True},
                headers=headers,
            )
            assert gen1.status_code == 201, gen1.text
            inv = gen1.json()
            inv_id = inv["id"]
            assert inv["status"] == "ISSUED"
            assert inv["is_sandbox"] is True
            assert inv["total_amount"] == "31.90"  # 29.00 + 10% tax

            # Replay with same idempotency_key returns existing invoice
            gen_idem = await client.post(
                "/saas/billing/invoices/generate",
                json={"idempotency_key": "inv-idemp-1", "issue_immediately": True},
                headers=headers,
            )
            assert gen_idem.status_code in {200, 201}
            assert gen_idem.json()["id"] == inv_id

            # Duplicate invoice for same active period without idempotency key -> 409
            gen_dup = await client.post(
                "/saas/billing/invoices/generate",
                json={"issue_immediately": True},
                headers=headers,
            )
            assert gen_dup.status_code == 409

            # Download standards-compliant PDF statement
            pdf_resp = await client.get(f"/saas/billing/invoices/{inv_id}/pdf", headers=headers)
            assert pdf_resp.status_code == 200
            assert pdf_resp.headers["content-type"].startswith("application/pdf")
            assert "attachment;" in pdf_resp.headers.get("content-disposition", "")
            assert pdf_resp.content.startswith(b"%PDF-1.4")
            assert b"%%EOF" in pdf_resp.content
            assert inv["invoice_number"].encode("latin-1") in pdf_resp.content
            assert b"SANDBOX" in pdf_resp.content

            # Admin applies $4.00 credit adjustment -> new subtotal 25.00 + 10% tax = 27.50
            adj_resp = await client.post(
                f"/saas/admin/billing/invoices/{inv_id}/adjustments",
                json={"adjustment_type": "credit", "amount": "4.00", "reason": "Sandbox goodwill credit"},
                headers=admin_headers,
            )
            assert adj_resp.status_code == 200, adj_resp.text
            adj_inv = adj_resp.json()
            assert adj_inv["adjustments_amount"] == "-4.00"
            assert adj_inv["tax_amount"] == "2.50"
            assert adj_inv["total_amount"] == "27.50"

            # Amount tampering protection on checkout
            tamper = await client.post(
                "/saas/billing/sandbox/checkout",
                json={"invoice_id": inv_id, "outcome": "success", "expected_amount": "1.00"},
                headers=headers,
            )
            assert tamper.status_code == 400
            assert tamper.json()["error"]["code"] == "amount_mismatch"

            # Simulate failed payment first
            fail_pay = await client.post(
                "/saas/billing/sandbox/checkout",
                json={
                    "invoice_id": inv_id,
                    "outcome": "failure",
                    "failure_code": "card_declined",
                },
                headers=headers,
            )
            assert fail_pay.status_code == 200
            assert fail_pay.json()["transaction"]["status"] == "FAILED"
            assert fail_pay.json()["invoice"]["status"] == "FAILED"

            # Simulate pending payment then settle via HMAC-verified webhook
            pend_pay = await client.post(
                "/saas/billing/sandbox/checkout",
                json={
                    "invoice_id": inv_id,
                    "outcome": "pending",
                    "idempotency_key": "pay-pending-1",
                },
                headers=headers,
            )
            assert pend_pay.status_code == 200
            tx_ref = pend_pay.json()["transaction"]["payment_reference"]
            assert pend_pay.json()["invoice"]["status"] == "PAYMENT_PENDING"

            # Invalid webhook signature rejected with 401
            wh_payload = {
                "event_id": "evt_sbx_0001",
                "event_type": "payment.succeeded",
                "payment_reference": tx_ref,
                "invoice_id": inv_id,
                "organization_id": acct["org_id"],
                "amount": "27.50",
            }
            raw_wh = json.dumps(wh_payload)
            bad_wh = await client.post(
                "/saas/billing/sandbox/webhook",
                content=raw_wh,
                headers={"Content-Type": "application/json", "X-Sandbox-Signature": "sha256=bad"},
            )
            assert bad_wh.status_code == 401

            # Valid HMAC webhook advances invoice -> PAID & prevents duplicate replay mutation
            sig = sign_sandbox_webhook(raw_wh, secret=settings.effective_billing_webhook_secret)
            good_wh = await client.post(
                "/saas/billing/sandbox/webhook",
                content=raw_wh,
                headers={"Content-Type": "application/json", "X-Sandbox-Signature": sig},
            )
            assert good_wh.status_code == 200, good_wh.text
            assert good_wh.json()["accepted"] is True
            assert good_wh.json()["duplicate"] is False
            assert good_wh.json()["invoice_status"] == "PAID"

            replay_wh = await client.post(
                "/saas/billing/sandbox/webhook",
                content=raw_wh,
                headers={"Content-Type": "application/json", "X-Sandbox-Signature": sig},
            )
            assert replay_wh.status_code == 200
            assert replay_wh.json()["duplicate"] is True

            # Immutability: PAID invoice blocks checkout, adjustments, and VOID transitions
            assert (
                await client.post(
                    "/saas/billing/sandbox/checkout",
                    json={"invoice_id": inv_id, "outcome": "success"},
                    headers=headers,
                )
            ).status_code == 409
            assert (
                await client.post(
                    f"/saas/admin/billing/invoices/{inv_id}/adjustments",
                    json={"adjustment_type": "credit", "amount": "1.00", "reason": "After paid"},
                    headers=admin_headers,
                )
            ).status_code == 409
            assert (
                await client.post(
                    f"/saas/admin/billing/invoices/{inv_id}/status",
                    json={"status": "VOID", "reason": "Cannot void paid"},
                    headers=admin_headers,
                )
            ).status_code == 409

            # Verify Phase 15 outbox captured billing notification emails cleanly
            async with factory() as db:
                emails = list(
                    (
                        await db.execute(
                            select(EmailOutboxRecord.email_type).where(
                                EmailOutboxRecord.organization_id == acct["org_id"]
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                assert "invoice_issued" in emails
                assert "payment_failed" in emails
                assert "subscription_changed" in emails
    finally:
        await _teardown_app(engine)


@pytest.mark.asyncio
async def test_phase16_subscription_lifecycle_rbac_isolation_and_zero_paid_guard(monkeypatch):
    app, engine, factory, settings = await _setup_app(monkeypatch)
    try:
        # Verify strict zero-paid payment guard blocks live payment execution
        disabled_provider = DisabledLivePaymentProvider()
        with pytest.raises(BudgetRestrictionError):
            await disabled_provider.process_payment(
                PaymentInitiationRequest(
                    organization_id="org-1",
                    invoice_id="inv-1",
                    amount=Decimal("10.00"),
                    currency="USD",
                    outcome="success",
                )
            )

        with pytest.raises(ValueError, match="Live billing cannot be enabled"):
            bad_settings = Settings(
                _env_file=None,
                environment="production",
                database_url=settings.database_url,
                require_auth=True,
                gateway_api_key_pepper=settings.gateway_api_key_pepper,
                gateway_api_key_hashes=settings.admin_api_key_hashes,
                admin_api_key_hashes=settings.admin_api_key_hashes,
                saas_session_secret=settings.saas_session_secret,
                byok_encryption_key=settings.byok_encryption_key,
                zero_paid_api_policy=True,
                allow_paid_providers=False,
                billing_live_payments_enabled=True,
                cors_origins=["https://gateway.example.com"],
            )
            bad_settings.validate_production_security()

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            org_a = await _register_org(client, "orga16@example.com", "Org A16")
            org_b = await _register_org(client, "orgb16@example.com", "Org B16")
            hdr_a = {
                "Authorization": f"Bearer {org_a['token']}",
                "X-Organization-ID": org_a["org_id"],
            }
            admin_hdr = {"Authorization": "Bearer plat_admin_16"}

            # Upgrade, downgrade, cancel, admin lifecycle transitions
            up = await client.post(
                "/saas/billing/subscription/upgrade",
                json={"plan_slug": "pro"},
                headers=hdr_a,
            )
            assert up.status_code == 200
            assert up.json()["plan_slug"] == "pro"

            bad_up = await client.post(
                "/saas/billing/subscription/upgrade",
                json={"plan_slug": "free"},
                headers=hdr_a,
            )
            assert bad_up.status_code == 400

            down = await client.post(
                "/saas/billing/subscription/downgrade",
                json={"plan_slug": "starter"},
                headers=hdr_a,
            )
            assert down.status_code == 200
            assert down.json()["plan_slug"] == "starter"

            # Admin simulates past_due (sets grace_period_end) -> expire -> reactivate
            pd = await client.post(
                f"/saas/admin/billing/subscriptions/{org_a['org_id']}/lifecycle",
                json={"action": "past_due", "grace_period_days": 5},
                headers=admin_hdr,
            )
            assert pd.status_code == 200
            assert pd.json()["status"] == "past_due"
            assert pd.json()["grace_period_end"] is not None

            exp = await client.post(
                f"/saas/admin/billing/subscriptions/{org_a['org_id']}/lifecycle",
                json={"action": "expire"},
                headers=admin_hdr,
            )
            assert exp.status_code == 200
            assert exp.json()["status"] == "expired"

            react = await client.post(
                f"/saas/admin/billing/subscriptions/{org_a['org_id']}/lifecycle",
                json={"action": "reactivate"},
                headers=admin_hdr,
            )
            assert react.status_code == 200
            assert react.json()["status"] == "active"

            canc = await client.post(
                "/saas/billing/subscription/cancel",
                json={"cancel_immediately": True, "reason": "Test end"},
                headers=hdr_a,
            )
            assert canc.status_code == 200
            assert canc.json()["status"] == "canceled"

            # Invalid renew on canceled subscription -> 409
            bad_renew = await client.post(
                f"/saas/admin/billing/subscriptions/{org_a['org_id']}/lifecycle",
                json={"action": "renew"},
                headers=admin_hdr,
            )
            assert bad_renew.status_code == 409

            # Non-admin user rejected on admin billing endpoints (403)
            non_admin = await client.get("/saas/admin/billing/overview", headers=hdr_a)
            assert non_admin.status_code in {401, 403}

            # Cross-tenant isolation: Org B cannot read Org A billing overview
            cross_org = await client.get(
                "/saas/billing/overview",
                headers={
                    "Authorization": f"Bearer {org_b['token']}",
                    "X-Organization-ID": org_a["org_id"],
                },
            )
            assert cross_org.status_code in {403, 404}

            # Admin overview succeeds and audit trail exists
            admin_ov = await client.get("/saas/admin/billing/overview", headers=admin_hdr)
            assert admin_ov.status_code == 200
            assert admin_ov.json()["sandbox_only"] is True
            assert admin_ov.json()["zero_paid_api_policy"] is True

            async with factory() as db:
                audits = list(
                    (await db.execute(select(AdminAuditLog.action))).scalars().all()
                )
                assert any("saas.billing." in a or "saas.admin.subscription_" in a for a in audits)
    finally:
        await _teardown_app(engine)
