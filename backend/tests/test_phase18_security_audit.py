"""Phase 18 security & reliability audit regression tests covering P18-01, P18-02, P18-03, SecretVault, and cross-tenant RBAC."""

from pathlib import Path
import tempfile

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import Settings, get_settings
from app.core.logging import redact_sensitive_text
from app.core.security import SecretVault, hash_api_key
from app.db import session as db_session_module
from app.db.base import Base
from app.main import create_app
from app.models.saas import UserRecord
from app.services.entitlement_service import EntitlementEngine

_TMP_DIRS: dict[int, tempfile.TemporaryDirectory[str]] = {}


async def _setup_app(monkeypatch):
    tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    db_file = Path(tmp_dir.name) / "phase18_test.db"
    db_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"
    engine = create_async_engine(db_url, poolclass=NullPool, connect_args={"timeout": 30})
    async with engine.begin() as conn:
        await conn.exec_driver_sql("PRAGMA journal_mode=WAL")
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(db_session_module, "_engine", engine)
    monkeypatch.setattr(db_session_module, "_session_factory", factory)

    pepper = "phase18-pepper-strong-32chars-xyz"
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=db_url,
        redis_url=None,
        redis_required=False,
        discovery_enabled=False,
        require_auth=True,
        gateway_api_key_pepper=pepper,
        gateway_api_key_hashes=[hash_api_key("gw_static_18", pepper=pepper)],
        admin_api_key_hashes=[hash_api_key("plat_admin_18", pepper=pepper)],
        saas_session_secret="phase18-session-secret-32chars!!",
        byok_encryption_key="phase18-byok-secret-32chars-key!!",
        billing_webhook_secret="phase18-webhook-secret-32chars!!",
        zero_paid_api_policy=True,
        allow_paid_providers=False,
        max_monthly_spend_usd=0.0,
        email_enabled=False,
        email_provider="none",
        email_worker_enabled=False,
    )
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    _TMP_DIRS[id(engine)] = tmp_dir
    return app, engine, factory


async def _teardown(engine):
    EntitlementEngine.invalidate_all()
    await engine.dispose()
    tmp = _TMP_DIRS.pop(id(engine), None)
    if tmp is not None:
        tmp.cleanup()


@pytest.mark.asyncio
async def test_p18_01_tenant_org_owner_blocked_from_global_platform_admin_endpoints(monkeypatch):
    """P18-01: Verify SaaS org_owner & org-scoped virtual admin keys cannot access global platform controls."""
    app, engine, factory = await _setup_app(monkeypatch)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            ra = await client.post(
                "/saas/auth/register",
                json={
                    "email": "tenant_owner_18@example.org",
                    "full_name": "Tenant Owner",
                    "password": "StrongPassword!123",
                    "organization_name": "Tenant Org 18",
                },
            )
            assert ra.status_code == 201, ra.text
            tok_a = ra.json()["access_token"]
            org_a = ra.json()["organizations"][0]["id"]
            hdr_org_a = {"Authorization": f"Bearer {tok_a}", "X-Organization-ID": org_a}

            # Create an org-scoped admin virtual API key inside Org A
            vk_resp = await client.post(
                f"/saas/orgs/{org_a}/api-keys",
                json={"name": "org-a-admin-key", "role": "admin"},
                headers=hdr_org_a,
            )
            assert vk_resp.status_code == 201
            vk_raw = vk_resp.json()["api_key"]
            hdr_vk = {"Authorization": f"Bearer {vk_raw}"}

            global_get_routes = (
                "/admin/providers",
                "/admin/models",
                "/admin/quotas",
                "/admin/discovery/status",
                "/admin/discovery/history",
                "/admin/rate-limits",
                "/admin/circuit-breakers",
                "/admin/circuit-breakers/groq",
                "/platform/overview",
                "/saas/admin/billing/overview",
            )
            for caller_hdr in (hdr_org_a, hdr_vk):
                for path in global_get_routes:
                    r = await client.get(path, headers=caller_hdr)
                    assert r.status_code == 403, f"Expected 403 for {path}, got {r.status_code}: {r.text}"

                for post_path in ("/admin/discovery/refresh", "/admin/circuit-breakers/groq/reset"):
                    rp = await client.post(post_path, headers=caller_hdr)
                    assert rp.status_code == 403, f"Expected 403 for {post_path}, got {rp.status_code}: {rp.text}"

            # Org-scoped routing/key management STILL works for Org A owner without leaking across tenants
            pol = await client.post(
                "/admin/routing-policies",
                json={
                    "name": "org-a-ollama-only",
                    "model_pattern": "qwen2.5:0.5b",
                    "strategy": "priority",
                    "provider_priority": ["ollama"],
                    "fallback_models": [],
                    "is_active": True,
                },
                headers=hdr_org_a,
            )
            assert pol.status_code == 201, pol.text

            # Platform admin static key succeeds cleanly
            plat_hdr = {"Authorization": "Bearer plat_admin_18"}
            for path in ("/admin/providers", "/admin/rate-limits", "/platform/overview", "/saas/admin/billing/overview"):
                pr = await client.get(path, headers=plat_hdr)
                assert pr.status_code == 200, f"Platform admin failed on {path}: {pr.status_code} {pr.text}"
    finally:
        await _teardown(engine)


@pytest.mark.asyncio
async def test_p18_02_unauthenticated_resend_verification_prevents_enumeration(monkeypatch):
    """P18-02: Unauthenticated resend-verification returns uniform status for verified, unverified, and nonexistent emails."""
    app, engine, factory = await _setup_app(monkeypatch)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            r_unv = await client.post(
                "/saas/auth/register",
                json={
                    "email": "unverified18@example.org",
                    "full_name": "Unverified",
                    "password": "StrongPassword!123",
                },
            )
            r_ver = await client.post(
                "/saas/auth/register",
                json={
                    "email": "verified18@example.org",
                    "full_name": "Verified",
                    "password": "StrongPassword!123",
                },
            )
            assert r_unv.status_code == 201 and r_ver.status_code == 201
            ver_token = r_ver.json()["access_token"]

            async with factory() as db:
                u = (
                    await db.execute(select(UserRecord).where(UserRecord.email == "verified18@example.org"))
                ).scalar_one()
                u.is_email_verified = True
                await db.commit()

            # Unauthenticated probes across all three account states must be indistinguishable
            statuses = []
            for email in ("unverified18@example.org", "verified18@example.org", "nonexistent18@example.org"):
                res = await client.post("/saas/auth/resend-verification", json={"email": email})
                assert res.status_code == 200
                statuses.append(res.json()["delivery_status"])
            assert len(set(statuses)) == 1
            assert "already_verified" not in statuses

            # Authenticated verified caller still sees their own already_verified status cleanly
            self_res = await client.post(
                "/saas/auth/resend-verification",
                json={},
                headers={"Authorization": f"Bearer {ver_token}"},
            )
            assert self_res.status_code == 200
            assert self_res.json()["delivery_status"] == "already_verified"
    finally:
        await _teardown(engine)


def test_p18_03_redaction_and_secret_vault_cryptographic_boundaries() -> None:
    """P18-03 + SecretVault: Verify extended log redaction and AES-256-GCM AAD/tamper/rotation safety."""
    raw_log = (
        "billing_webhook_secret=whsec_supersecret999 X-Sandbox-Signature: sha256=deadbeef1234 "
        "groq_api_key=gsk_FakeKeySecret123456 gemini_api_key=AIzaFakeSecret12345678 "
        "huggingface_api_token=hf_FakeSecretToken123456 "
        "token=usess_headerpayload.signaturevalue vault:v2:k1:aaaaaaaaaaaa:bbbbbbbbbbbb"
    )
    redacted = redact_sensitive_text(raw_log)
    for leaked in (
        "whsec_supersecret999",
        "sha256=deadbeef1234",
        "gsk_FakeKeySecret123456",
        "AIzaFakeSecret12345678",
        "hf_FakeSecretToken123456",
        "usess_headerpayload",
        "vault:v2:k1",
    ):
        assert leaked not in redacted

    vault_k1 = SecretVault("master-secret-k1-32-chars-minimum", key_id="k1")
    aad_a = "org-a:groq"
    env = vault_k1.encrypt("gsk_secret_value_abc", aad=aad_a)
    assert env.startswith("vault:v2:k1:")
    assert vault_k1.decrypt(env, aad=aad_a) == "gsk_secret_value_abc"

    # Wrong tenant/provider AAD fails closed
    with pytest.raises(ValueError):
        vault_k1.decrypt(env, aad="org-b:groq")
    with pytest.raises(ValueError):
        vault_k1.decrypt(env, aad="org-a:ollama")

    # Tampered ciphertext or auth tag fails closed
    parts = env.split(":", 4)
    tampered = ":".join([parts[0], parts[1], parts[2], parts[3], "Z" + parts[4][1:]])
    with pytest.raises(ValueError):
        vault_k1.decrypt(tampered, aad=aad_a)

    # Zero-downtime rotation k1 -> k2
    vault_k2 = SecretVault(
        "master-secret-k2-32-chars-minimum",
        key_id="k2",
        previous_keys={"k1": "master-secret-k1-32-chars-minimum"},
    )
    assert vault_k2.needs_rotation(env) is True
    rotated = vault_k2.rotate_envelope(env, aad=aad_a)
    assert rotated.startswith("vault:v2:k2:")
    assert vault_k2.needs_rotation(rotated) is False
    assert vault_k2.decrypt(rotated, aad=aad_a) == "gsk_secret_value_abc"
