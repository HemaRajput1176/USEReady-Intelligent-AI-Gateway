"""Regression tests for Account & Session management, org-admin session administration, and platform-admin retention cleanup."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import Settings, get_settings
from app.core.security import hash_api_key
from app.db import session as db_session_module
from app.db.base import Base
from app.main import create_app
from app.models.audit import AdminAuditLog
from app.models.saas import OrganizationMemberRecord, UserRecord, UserSessionRecord
from app.services.entitlement_service import EntitlementEngine

_TMP_DIRS: dict[int, tempfile.TemporaryDirectory[str]] = {}


async def _setup_app(monkeypatch):
    tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    db_file = Path(tmp_dir.name) / "account_sessions_test.db"
    db_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"
    engine = create_async_engine(db_url, poolclass=NullPool, connect_args={"timeout": 30})
    async with engine.begin() as conn:
        await conn.exec_driver_sql("PRAGMA journal_mode=WAL")
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(db_session_module, "_engine", engine)
    monkeypatch.setattr(db_session_module, "_session_factory", factory)

    pepper = "account-sessions-pepper-32chars-xyz"
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=db_url,
        redis_url=None,
        redis_required=False,
        discovery_enabled=False,
        require_auth=True,
        gateway_api_key_pepper=pepper,
        gateway_api_key_hashes=[hash_api_key("gw_static_acct", pepper=pepper)],
        admin_api_key_hashes=[hash_api_key("plat_admin_acct", pepper=pepper)],
        saas_session_secret="account-sessions-secret-32chars!!",
        byok_encryption_key="account-sessions-byok-32chars-key!!",
        billing_webhook_secret="account-sessions-webhook-32chars!!",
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
    tmp_dir = _TMP_DIRS.pop(id(engine), None)
    if tmp_dir is not None:
        tmp_dir.cleanup()


async def _register_user(client: httpx.AsyncClient, email: str, password: str, full_name: str, org_name: str):
    resp = await client.post(
        "/saas/auth/register",
        json={
            "email": email,
            "password": password,
            "full_name": full_name,
            "organization_name": org_name,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _login_user(client: httpx.AsyncClient, email: str, password: str):
    resp = await client.post(
        "/saas/auth/login",
        json={"email": email, "password": password},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


@pytest.mark.asyncio
async def test_user_account_profile_password_sessions_activity_and_export(monkeypatch):
    app, engine, factory = await _setup_app(monkeypatch)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            reg = await _register_user(
                client,
                "owner@example.com",
                "StrongPass123!",
                "Owner User",
                "Owner Org",
            )
            token1 = reg["access_token"]
            headers1 = {"Authorization": f"Bearer {token1}"}

            # Second login creates a second active session
            login2 = await _login_user(client, "owner@example.com", "StrongPass123!")
            token2 = login2["access_token"]
            headers2 = {"Authorization": f"Bearer {token2}"}

            # PATCH /saas/auth/me
            me_resp = await client.patch(
                "/saas/auth/me",
                headers=headers2,
                json={"full_name": "Updated Owner"},
            )
            assert me_resp.status_code == 200, me_resp.text
            assert me_resp.json()["user"]["full_name"] == "Updated Owner"

            # GET /saas/auth/sessions
            sess_resp = await client.get("/saas/auth/sessions", headers=headers2)
            assert sess_resp.status_code == 200, sess_resp.text
            sessions = sess_resp.json()
            assert len(sessions) == 2
            other_session = next(s for s in sessions if not s["is_current"])

            # DELETE /saas/auth/sessions/{id}
            del_resp = await client.delete(
                f"/saas/auth/sessions/{other_session['id']}",
                headers=headers2,
            )
            assert del_resp.status_code == 200, del_resp.text

            # Revoked session token1 is rejected
            me_revoked = await client.get("/saas/auth/me", headers=headers1)
            assert me_revoked.status_code == 401

            # Create a 3rd session and test revoke-others
            login3 = await _login_user(client, "owner@example.com", "StrongPass123!")
            token3 = login3["access_token"]
            headers3 = {"Authorization": f"Bearer {token3}"}

            rev_others = await client.post("/saas/auth/sessions/revoke-others", headers=headers3)
            assert rev_others.status_code == 200, rev_others.text
            assert rev_others.json()["revoked_count"] >= 1

            # token2 should now be rejected
            me_revoked2 = await client.get("/saas/auth/me", headers=headers2)
            assert me_revoked2.status_code == 401

            # POST /saas/auth/password/change
            pw_resp = await client.post(
                "/saas/auth/password/change",
                headers=headers3,
                json={
                    "current_password": "StrongPass123!",
                    "new_password": "NewStrongPass456!",
                },
            )
            assert pw_resp.status_code == 200, pw_resp.text

            # GET /saas/auth/activity
            act_resp = await client.get("/saas/auth/activity", headers=headers3)
            assert act_resp.status_code == 200, act_resp.text
            assert isinstance(act_resp.json()["items"], list)

            # GET /saas/auth/export (zero secrets, audited)
            exp_resp = await client.get("/saas/auth/export", headers=headers3)
            assert exp_resp.status_code == 200, exp_resp.text
            exp_data = exp_resp.json()
            assert exp_data["user"]["email"] == "owner@example.com"
            assert "password_hash" not in exp_data["user"]
            assert "exported_at" in exp_data

            async with factory() as db:
                audit_rows = (
                    await db.execute(
                        select(AdminAuditLog).where(AdminAuditLog.action == "saas.account.exported")
                    )
                ).scalars().all()
                assert len(audit_rows) == 1
    finally:
        await _teardown(engine)


@pytest.mark.asyncio
async def test_org_admin_session_management_and_rbac(monkeypatch):
    app, engine, factory = await _setup_app(monkeypatch)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            # Org A owner
            org_a = await _register_user(
                client, "orga_owner@example.com", "StrongPass123!", "OrgA Owner", "Org A"
            )
            org_a_id = org_a["organizations"][0]["id"]
            owner_a_headers = {"Authorization": f"Bearer {org_a['access_token']}"}

            # Org B owner (cross-tenant)
            org_b = await _register_user(
                client, "orgb_owner@example.com", "StrongPass123!", "OrgB Owner", "Org B"
            )
            owner_b_headers = {"Authorization": f"Bearer {org_b['access_token']}"}

            # Developer user added to Org A
            dev_reg = await _register_user(
                client, "dev_a@example.com", "StrongPass123!", "Dev User", "Dev Personal Org"
            )
            dev_headers = {"Authorization": f"Bearer {dev_reg['access_token']}"}

            async with factory() as db:
                dev_user = (
                    await db.execute(select(UserRecord).where(UserRecord.email == "dev_a@example.com"))
                ).scalar_one()
                db.add(
                    OrganizationMemberRecord(
                        organization_id=org_a_id,
                        user_id=dev_user.id,
                        role_slug="developer",
                        is_active=True,
                    )
                )
                await db.commit()

            # Developer cannot list Org A sessions -> 403
            dev_list = await client.get(f"/saas/orgs/{org_a_id}/sessions", headers=dev_headers)
            assert dev_list.status_code == 403

            # Cross-org owner B cannot list Org A sessions -> 403
            cross_list = await client.get(f"/saas/orgs/{org_a_id}/sessions", headers=owner_b_headers)
            assert cross_list.status_code == 403

            # Org A owner lists Org A sessions with search & status filter
            list_resp = await client.get(
                f"/saas/orgs/{org_a_id}/sessions?status=active&search=dev_a",
                headers=owner_a_headers,
            )
            assert list_resp.status_code == 200, list_resp.text
            data = list_resp.json()
            assert data["total"] >= 1
            dev_session_id = data["items"][0]["id"]

            # Org A owner revokes developer's session
            rev_resp = await client.delete(
                f"/saas/orgs/{org_a_id}/sessions/{dev_session_id}",
                headers=owner_a_headers,
            )
            assert rev_resp.status_code == 200, rev_resp.text

            # Developer's revoked session is rejected
            dev_me = await client.get("/saas/auth/me", headers=dev_headers)
            assert dev_me.status_code == 401
    finally:
        await _teardown(engine)


@pytest.mark.asyncio
async def test_platform_admin_sessions_and_safe_retention_cleanup(monkeypatch):
    app, engine, factory = await _setup_app(monkeypatch)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            owner = await _register_user(
                client, "plat_test@example.com", "StrongPass123!", "Plat Test", "Plat Org"
            )
            owner_headers = {"Authorization": f"Bearer {owner['access_token']}"}
            plat_headers = {"Authorization": "Bearer plat_admin_acct"}

            # org_owner is blocked from platform-admin endpoints -> 403
            forbidden = await client.get("/saas/admin/sessions", headers=owner_headers)
            assert forbidden.status_code == 403

            # Insert an old expired session and an old revoked session
            async with factory() as db:
                user = (
                    await db.execute(select(UserRecord).where(UserRecord.email == "plat_test@example.com"))
                ).scalar_one()
                old_time = datetime.now(timezone.utc) - timedelta(days=120)
                db.add(
                    UserSessionRecord(
                        user_id=user.id,
                        token_jti="old-expired-jti",
                        is_revoked=False,
                        expires_at=old_time,
                        created_at=old_time,
                    )
                )
                db.add(
                    UserSessionRecord(
                        user_id=user.id,
                        token_jti="old-revoked-jti",
                        is_revoked=True,
                        expires_at=datetime.now(timezone.utc) + timedelta(days=10),
                        created_at=old_time,
                    )
                )
                await db.commit()

            # Platform admin lists all sessions
            list_resp = await client.get("/saas/admin/sessions?status=all", headers=plat_headers)
            assert list_resp.status_code == 200, list_resp.text
            assert list_resp.json()["total"] >= 3

            # Platform admin runs retention cleanup (90 days)
            clean_resp = await client.post(
                "/saas/admin/sessions/cleanup?retention_days=90",
                headers=plat_headers,
            )
            assert clean_resp.status_code == 200, clean_resp.text
            assert clean_resp.json()["deleted_count"] == 2

            # Active session is still intact and AdminAuditLog is preserved
            me_ok = await client.get("/saas/auth/me", headers=owner_headers)
            assert me_ok.status_code == 200

            async with factory() as db:
                audit_rows = (
                    await db.execute(
                        select(AdminAuditLog).where(
                            AdminAuditLog.action == "saas.platform.sessions.cleanup"
                        )
                    )
                ).scalars().all()
                assert len(audit_rows) == 1
    finally:
        await _teardown(engine)
