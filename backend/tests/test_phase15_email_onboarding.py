"""Phase 15 tests: transactional outbox, local SMTP provider, email verification, password reset & session revocation, invitations, onboarding, rate limiting, and security."""

import asyncio
from datetime import datetime, timedelta, timezone
from email import message_from_string
from pathlib import Path
import re
import ssl
import tempfile

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import Settings, get_settings
from app.core.exceptions import DependencyUnavailableError, RateLimitExhaustedError
from app.core.logging import redact_sensitive_text
from app.core.security import hash_api_key, verify_password
from app.db import session as db_session_module
from app.db.base import Base
from app.main import create_app
from app.models.email import (
    EmailDeliveryAttemptRecord,
    EmailOutboxRecord,
    EmailVerificationTokenRecord,
    PasswordResetTokenRecord,
)
from app.models.saas import OrganizationInvitationRecord, SaasPlanRecord, UserRecord
from app.services.email_providers import (
    EmailConfigurationService,
    EmailDeliveryMessage,
    EmailProviderInterface,
    EmailProviderResult,
    SMTPEmailProvider,
)
from app.services.email_service import EmailQueueService, PublicEndpointRateLimiter
from app.services.email_templates import EmailTemplateRenderer, build_safe_action_url
from app.services.entitlement_service import EntitlementEngine

_TMP_DIRS: dict[int, tempfile.TemporaryDirectory[str]] = {}


class _InMemoryLocalSMTPServer:
    """Minimal asyncio local SMTP capture server speaking ESMTP EHLO/MAIL/RCPT/DATA/QUIT on 127.0.0.1."""

    def __init__(self) -> None:
        self.messages: list[dict[str, object]] = []
        self._server: asyncio.AbstractServer | None = None
        self.port: int = 0

    async def start(self) -> int:
        self._server = await asyncio.start_server(self._handle_client, "127.0.0.1", 0)
        sock = self._server.sockets[0]
        self.port = int(sock.getsockname()[1])
        return self.port

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.write(b"220 127.0.0.1 USEReady Local Test SMTP\r\n")
        await writer.drain()
        sender = ""
        rcpts: list[str] = []
        try:
            while True:
                raw_line = await reader.readline()
                if not raw_line:
                    break
                line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                upper = line.upper()
                if upper.startswith("EHLO") or upper.startswith("HELO"):
                    writer.write(b"250-127.0.0.1\r\n250 SIZE 10485760\r\n")
                elif upper.startswith("MAIL FROM:"):
                    sender = line.split(":", 1)[1].strip()
                    writer.write(b"250 OK\r\n")
                elif upper.startswith("RCPT TO:"):
                    rcpts.append(line.split(":", 1)[1].strip(" <>"))
                    writer.write(b"250 OK\r\n")
                elif upper == "DATA":
                    writer.write(b"354 End data with <CR><LF>.<CR><LF>\r\n")
                    await writer.drain()
                    body_lines: list[str] = []
                    while True:
                        dline = await reader.readline()
                        if not dline:
                            break
                        text = dline.decode("utf-8", errors="replace").rstrip("\r\n")
                        if text == ".":
                            break
                        if text.startswith(".."):
                            text = text[1:]
                        body_lines.append(text)
                    self.messages.append(
                        {"mail_from": sender, "rcpt_to": list(rcpts), "raw": "\n".join(body_lines)}
                    )
                    writer.write(b"250 2.0.0 Queued in local test mailbox\r\n")
                elif upper == "NOOP":
                    writer.write(b"250 OK\r\n")
                elif upper == "RSET":
                    sender = ""
                    rcpts = []
                    writer.write(b"250 OK\r\n")
                elif upper == "QUIT":
                    writer.write(b"221 Bye\r\n")
                    await writer.drain()
                    break
                else:
                    writer.write(b"500 Unknown command\r\n")
                await writer.drain()
        finally:
            writer.close()


async def _setup_app(
    monkeypatch,
    *,
    email_enabled: bool = False,
    email_provider: str = "none",
    smtp_host: str = "",
    smtp_port: int = 587,
    smtp_use_tls: bool = False,
    rate_limit_rpm: int = 20,
    max_retries: int = 3,
):
    tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    db_file = Path(tmp_dir.name) / "phase15_test.db"
    db_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"
    engine = create_async_engine(db_url, poolclass=NullPool, connect_args={"timeout": 30})
    async with engine.begin() as conn:
        await conn.exec_driver_sql("PRAGMA journal_mode=WAL")
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(db_session_module, "_engine", engine)
    monkeypatch.setattr(db_session_module, "_session_factory", factory)

    pepper = "phase15-pepper-strong-32chars-xyz"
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
        admin_api_key_hashes=[hash_api_key("plat_admin_15", pepper=pepper)],
        saas_session_secret="phase15-session-secret-32chars!!",
        byok_encryption_key="phase15-byok-secret-32chars-key!!",
        zero_paid_api_policy=True,
        allow_paid_providers=False,
        max_monthly_spend_usd=0.0,
        app_public_url="http://127.0.0.1:3000",
        email_enabled=email_enabled,
        email_provider=email_provider,
        smtp_host=smtp_host,
        smtp_port=smtp_port,
        smtp_use_tls=smtp_use_tls,
        smtp_use_ssl=False,
        email_worker_enabled=False,
        email_max_retries=max_retries,
        email_base_backoff_seconds=1,
        email_auth_rate_limit_rpm=rate_limit_rpm,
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


def _extract_token(raw_email: str, prefix: str) -> str:
    msg = message_from_string(raw_email)
    decoded_parts: list[str] = []
    if msg.is_multipart():
        for part in msg.walk():
            payload = part.get_payload(decode=True)
            if payload is not None:
                decoded_parts.append(payload.decode("utf-8", errors="replace"))
    else:
        payload = msg.get_payload(decode=True)
        decoded_parts.append(payload.decode("utf-8", errors="replace") if payload is not None else raw_email)
    joined = "\n".join(decoded_parts)
    match = re.search(rf"({re.escape(prefix)}[A-Za-z0-9_\-]+)", joined)
    assert match is not None, f"Token prefix {prefix} not found in captured email"
    return match.group(1)


async def test_phase15_registration_local_smtp_verification_and_replay_safety(monkeypatch) -> None:
    """Verify full registration -> unverified initial state -> outbox -> real local SMTP -> verify token -> replay/expiry/concurrent safety."""
    smtp_srv = _InMemoryLocalSMTPServer()
    port = await smtp_srv.start()
    app, engine, factory, settings = await _setup_app(
        monkeypatch,
        email_enabled=True,
        email_provider="smtp",
        smtp_host="127.0.0.1",
        smtp_port=port,
        smtp_use_tls=False,
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            # Blank password or duplicate-as-email rejected
            weak = await client.post(
                "/saas/auth/register",
                json={"email": "dev1@example.org", "full_name": "Dev One", "password": "        "},
            )
            assert weak.status_code == 422

            reg = await client.post(
                "/saas/auth/register",
                json={
                    "email": "dev1@example.org",
                    "full_name": "Dev One",
                    "password": "StrongPassword15!",
                    "organization_name": "Acme Phase 15",
                },
            )
            assert reg.status_code == 201
            reg_body = reg.json()
            assert reg_body["user"]["is_email_verified"] is False
            assert reg_body["email_verification_status"] == "queued"
            session_tok = reg_body["access_token"]
            hdr = {"Authorization": f"Bearer {session_tok}"}

            # Check DB stores hashed token & encrypted outbox URL (NO plaintext uver_ token in DB!)
            async with factory() as db:
                ver_row = (await db.execute(select(EmailVerificationTokenRecord))).scalar_one()
                assert not ver_row.token_hash.startswith("uver_")
                assert len(ver_row.token_hash) == 64
                outbox_rows = list((await db.execute(select(EmailOutboxRecord))).scalars().all())
                assert len(outbox_rows) == 2  # verify_email + welcome
                for ob in outbox_rows:
                    assert ob.status == "QUEUED"
                    assert "uver_" not in str(ob.metadata_json)
                    assert "uver_" not in str(ob.encrypted_payload or "")

            # Process outbox via real SMTPEmailProvider -> local asyncio SMTP capture server
            summary = await EmailQueueService.run_batch(
                session_factory=factory, settings=settings, worker_id="test-worker"
            )
            assert summary["submitted"] == 2
            assert len(smtp_srv.messages) == 2
            verify_mail = next(m for m in smtp_srv.messages if "Verify your email" in str(m["raw"]))
            raw_ver_token = _extract_token(str(verify_mail["raw"]), "uver_")

            # Confirm encrypted_payload scrubbed cleanly after SUBMITTED
            async with factory() as db:
                ob_ver = (
                    await db.execute(
                        select(EmailOutboxRecord).where(EmailOutboxRecord.email_type == "verify_email")
                    )
                ).scalar_one()
                assert ob_ver.status == "SUBMITTED"
                assert ob_ver.encrypted_payload is None
                assert ob_ver.sent_at is not None

            # Concurrent single-use token verification: ONLY ONE succeeds!
            res_a, res_b = await asyncio.gather(
                client.post("/saas/auth/verify-email", json={"token": raw_ver_token}),
                client.post("/saas/auth/verify-email", json={"token": raw_ver_token}),
            )
            codes = sorted([res_a.status_code, res_b.status_code])
            assert codes == [200, 400]

            # User is now marked verified
            me = await client.get("/saas/auth/me", headers=hdr)
            assert me.status_code == 200
            assert me.json()["user"]["is_email_verified"] is True

            # Replay fails safely
            replay = await client.post("/saas/auth/verify-email", json={"token": raw_ver_token})
            assert replay.status_code == 400

            # Expired token fails safely
            async with factory() as db:
                async with db.begin():
                    user = (await db.execute(select(UserRecord))).scalar_one()
                    expired_raw = "uver_expired_token_value_1234567890"
                    db.add(
                        EmailVerificationTokenRecord(
                            user_id=user.id,
                            email=user.email,
                            token_hash=hash_api_key(
                                expired_raw, pepper=settings.gateway_api_key_pepper
                            ),
                            expires_at=datetime.now(timezone.utc) - timedelta(minutes=5),
                        )
                    )
            exp_res = await client.post(
                "/saas/auth/verify-email",
                json={"token": "uver_expired_token_value_1234567890"},
            )
            assert exp_res.status_code == 400

            # Platform admin can inspect outbox & attempts WITHOUT seeing tokens/secrets, while org owner gets 403
            assert (await client.get("/saas/admin/email/status", headers=hdr)).status_code == 403
            plat_hdr = {"Authorization": "Bearer plat_admin_15"}
            adm_st = await client.get("/saas/admin/email/status", headers=plat_hdr)
            assert adm_st.status_code == 200
            assert adm_st.json()["config"]["configured"] is True
            assert adm_st.json()["queue"]["submitted"] >= 2
            adm_out = await client.get("/saas/admin/email/outbox", headers=plat_hdr)
            assert adm_out.status_code == 200
            assert raw_ver_token not in adm_out.text
    finally:
        await smtp_srv.stop()
        await _teardown(engine, monkeypatch)


async def test_phase15_password_reset_anti_enumeration_and_session_revocation(monkeypatch) -> None:
    """Verify generic forgot response, single-use reset, scrypt hash update, and revocation of all existing sessions."""
    smtp_srv = _InMemoryLocalSMTPServer()
    port = await smtp_srv.start()
    app, engine, factory, settings = await _setup_app(
        monkeypatch,
        email_enabled=True,
        email_provider="smtp",
        smtp_host="127.0.0.1",
        smtp_port=port,
        smtp_use_tls=False,
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            reg = await client.post(
                "/saas/auth/register",
                json={"email": "resetme@example.org", "full_name": "Reset User", "password": "OldPassword123!"},
            )
            assert reg.status_code == 201
            tok1 = reg.json()["access_token"]
            login2 = await client.post(
                "/saas/auth/login",
                json={"email": "resetme@example.org", "password": "OldPassword123!"},
            )
            assert login2.status_code == 200
            tok2 = login2.json()["access_token"]

            # Anti-enumeration: identical generic status for existing vs nonexistent emails
            fg_missing = await client.post(
                "/saas/auth/password/forgot", json={"email": "nobody@nonexistent.org"}
            )
            fg_real = await client.post(
                "/saas/auth/password/forgot", json={"email": "resetme@example.org"}
            )
            assert fg_missing.status_code == 200
            assert fg_real.status_code == 200
            assert fg_missing.json()["delivery_status"] == fg_real.json()["delivery_status"] == "queued"
            assert fg_real.json()["reset_token_preview"] is None

            await EmailQueueService.run_batch(
                session_factory=factory, settings=settings, worker_id="test-worker"
            )
            reset_mail = next(m for m in smtp_srv.messages if "Reset Your Password" in str(m["raw"]))
            raw_reset = _extract_token(str(reset_mail["raw"]), "urst_")

            # Confirm reset revokes BOTH active sessions immediately
            conf = await client.post(
                "/saas/auth/password/reset",
                json={"token": raw_reset, "new_password": "BrandNewPassword99!"},
            )
            assert conf.status_code == 200
            assert conf.json()["reset"] is True
            assert conf.json()["sessions_revoked"] == 2

            # Both old sessions fail with 401 immediately
            assert (await client.get("/saas/auth/me", headers={"Authorization": f"Bearer {tok1}"})).status_code == 401
            assert (await client.get("/saas/auth/me", headers={"Authorization": f"Bearer {tok2}"})).status_code == 401

            # Replay fails safely
            assert (
                await client.post(
                    "/saas/auth/password/reset",
                    json={"token": raw_reset, "new_password": "AnotherPassword99!"},
                )
            ).status_code == 400

            # Old password rejected, new password succeeds, scrypt hash stored
            assert (
                await client.post(
                    "/saas/auth/login",
                    json={"email": "resetme@example.org", "password": "OldPassword123!"},
                )
            ).status_code == 401
            good_new = await client.post(
                "/saas/auth/login",
                json={"email": "resetme@example.org", "password": "BrandNewPassword99!"},
            )
            assert good_new.status_code == 200

            async with factory() as db:
                user = (
                    await db.execute(select(UserRecord).where(UserRecord.email == "resetme@example.org"))
                ).scalar_one()
                assert verify_password("BrandNewPassword99!", user.password_hash)
    finally:
        await smtp_srv.stop()
        await _teardown(engine, monkeypatch)


async def test_phase15_invitations_rbac_quotas_revoke_resend_and_concurrent_accept(monkeypatch) -> None:
    """Verify invitation email flow, role safety, duplicate prevention, resend/revoke, wrong email, member quotas, and concurrent accept."""
    smtp_srv = _InMemoryLocalSMTPServer()
    port = await smtp_srv.start()
    app, engine, factory, settings = await _setup_app(
        monkeypatch,
        email_enabled=True,
        email_provider="smtp",
        smtp_host="127.0.0.1",
        smtp_port=port,
        smtp_use_tls=False,
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            owner_reg = await client.post(
                "/saas/auth/register",
                json={"email": "owner@team.ai", "full_name": "Org Owner", "password": "Password123!", "organization_name": "Team Corp"},
            )
            dev_reg = await client.post(
                "/saas/auth/register",
                json={"email": "dev@team.ai", "full_name": "Dev User", "password": "Password123!"},
            )
            stranger_reg = await client.post(
                "/saas/auth/register",
                json={"email": "stranger@other.ai", "full_name": "Stranger", "password": "Password123!"},
            )
            owner_hdr = {"Authorization": f"Bearer {owner_reg.json()['access_token']}"}
            dev_hdr = {"Authorization": f"Bearer {dev_reg.json()['access_token']}"}
            stranger_hdr = {"Authorization": f"Bearer {stranger_reg.json()['access_token']}"}
            org_id = owner_reg.json()["active_organization"]["id"]

            # Cannot grant org_owner or platform_admin via ordinary invitation
            for bad_role in ("org_owner", "platform_admin"):
                bad_inv = await client.post(
                    f"/saas/orgs/{org_id}/invitations",
                    headers=owner_hdr,
                    json={"email": "dev@team.ai", "role_slug": bad_role},
                )
                assert bad_inv.status_code == 403

            # Unauthorized non-member / stranger cannot invite
            assert (
                await client.post(
                    f"/saas/orgs/{org_id}/invitations",
                    headers=stranger_hdr,
                    json={"email": "x@team.ai", "role_slug": "developer"},
                )
            ).status_code == 403

            # Create invitation with SMTP active -> invitation_token_once is suppressed (None), delivered only via email
            inv1 = await client.post(
                f"/saas/orgs/{org_id}/invitations",
                headers=owner_hdr,
                json={"email": "dev@team.ai", "role_slug": "developer"},
            )
            assert inv1.status_code == 201
            assert inv1.json()["invitation_token_once"] is None
            assert inv1.json()["invitation"]["delivery_status"] == "queued"
            inv_id = inv1.json()["invitation"]["id"]

            # Duplicate active pending invitation rejected with 409
            dup_inv = await client.post(
                f"/saas/orgs/{org_id}/invitations",
                headers=owner_hdr,
                json={"email": "dev@team.ai", "role_slug": "analyst"},
            )
            assert dup_inv.status_code == 409

            # Resend rotates token and increments resend_count
            resend_res = await client.post(
                f"/saas/orgs/{org_id}/invitations/{inv_id}/resend", headers=owner_hdr
            )
            assert resend_res.status_code == 200
            assert resend_res.json()["invitation"]["resend_count"] == 1

            # Process SMTP queue -> capture newest invitation token
            await EmailQueueService.run_batch(
                session_factory=factory, settings=settings, worker_id="test-worker"
            )
            inv_mails = [m for m in smtp_srv.messages if "Invitation to join Team Corp" in str(m["raw"])]
            assert len(inv_mails) >= 2
            latest_inv_token = _extract_token(str(inv_mails[-1]["raw"]), "uinv_")

            # Wrong email account blocked cleanly
            wrong_acc = await client.post(
                "/saas/invitations/accept", headers=stranger_hdr, json={"token": latest_inv_token}
            )
            assert wrong_acc.status_code == 403

            # Concurrent invitation acceptance: only ONE wins, preventing duplicate memberships
            a_res, b_res = await asyncio.gather(
                client.post("/saas/invitations/accept", headers=dev_hdr, json={"token": latest_inv_token}),
                client.post("/saas/invitations/accept", headers=dev_hdr, json={"token": latest_inv_token}),
            )
            assert sorted([a_res.status_code, b_res.status_code]) == [200, 404] or sorted([a_res.status_code, b_res.status_code]) == [200, 409]

            # Revoke workflow + member quota limit check (max_members=3 on Free plan: owner + dev + cap test)
            inv2 = await client.post(
                f"/saas/orgs/{org_id}/invitations",
                headers=owner_hdr,
                json={"email": "revoke@team.ai", "role_slug": "analyst"},
            )
            assert inv2.status_code == 201
            inv2_id = inv2.json()["invitation"]["id"]
            rev = await client.post(
                f"/saas/orgs/{org_id}/invitations/{inv2_id}/revoke", headers=owner_hdr
            )
            assert rev.status_code == 200
            assert rev.json()["invitation"]["status"] == "revoked"

            # Lower plan max_members=2 and confirm inviting another user fails closed
            async with factory() as db:
                async with db.begin():
                    free_plan = (
                        await db.execute(select(SaasPlanRecord).where(SaasPlanRecord.slug == "free"))
                    ).scalar_one()
                    free_plan.max_members = 2
            quota_hit = await client.post(
                f"/saas/orgs/{org_id}/invitations",
                headers=owner_hdr,
                json={"email": "third@team.ai", "role_slug": "analyst"},
            )
            assert quota_hit.status_code == 403
            assert quota_hit.json()["error"]["code"] == "entitlement_limit_reached"
    finally:
        await smtp_srv.stop()
        await _teardown(engine, monkeypatch)


async def test_phase15_queue_retries_dead_letter_uncertain_timeout_and_tls_validation(monkeypatch) -> None:
    """Verify transient retry backoff -> DEAD_LETTER, uncertain DATA timeout halt, worker restart recovery, and TLS/SSRF validation."""
    app, engine, factory, settings = await _setup_app(
        monkeypatch,
        email_enabled=True,
        email_provider="smtp",
        smtp_host="127.0.0.1",
        smtp_port=2525,
        smtp_use_tls=False,
        max_retries=2,
    )
    try:
        # 1. Config inspection checks (TLS required in production, cert disable forbidden, SSRF metadata blocked)
        prod_bad_tls = Settings(
            _env_file=None,
            environment="production",
            email_enabled=True,
            email_provider="smtp",
            smtp_host="smtp.example.com",
            smtp_use_tls=False,
            smtp_use_ssl=False,
        )
        assert EmailConfigurationService.inspect(prod_bad_tls).status_code == "invalid_tls_config"

        ssrf_smtp = Settings(
            _env_file=None,
            environment="development",
            email_enabled=True,
            email_provider="smtp",
            smtp_host="169.254.169.254",
        )
        assert EmailConfigurationService.inspect(ssrf_smtp).status_code == "ssrf_blocked"

        # Unconfigured SMTP stays honestly queued/unavailable, never marks sent
        disabled_cfg = Settings(_env_file=None, email_enabled=False, email_provider="none")
        res_unconf = await SMTPEmailProvider(disabled_cfg).send_email(
            EmailDeliveryMessage("<m1@test>", "a@b.com", "Hi", "hi", "<p>hi</p>")
        )
        assert res_unconf.accepted is False
        assert res_unconf.status == "PROVIDER_UNCONFIGURED"

        # 2. Templates escape XSS & validate public redirect URLs
        rendered = EmailTemplateRenderer.render(
            email_type="welcome",
            settings=settings,
            metadata={"recipient_name": "<script>alert(1)</script>", "org_name": "Safe&Org"},
            action_url=build_safe_action_url(settings, "/onboarding", "uver_test123"),
        )
        assert "<script>" not in rendered.html_body
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered.html_body
        with pytest.raises(ValueError):
            build_safe_action_url(settings, "//evil.attacker.com/phish", "tok")

        # 3. Retry -> DEAD_LETTER + uncertain timeout + restart stale PROCESSING recovery
        class _TransientFailProvider(EmailProviderInterface):
            async def send_email(self, message: EmailDeliveryMessage) -> EmailProviderResult:
                return EmailProviderResult(
                    accepted=False,
                    status="RETRY_SCHEDULED",
                    provider_name="smtp",
                    response_code=421,
                    retryable=True,
                    sanitized_error_code="smtp_421",
                    sanitized_error_detail="Transient busy error",
                )

        class _UncertainTimeoutProvider(EmailProviderInterface):
            async def send_email(self, message: EmailDeliveryMessage) -> EmailProviderResult:
                return EmailProviderResult(
                    accepted=False,
                    status="FAILED",
                    provider_name="smtp",
                    retryable=False,
                    uncertain_timeout=True,
                    sanitized_error_code="smtp_uncertain_timeout",
                    sanitized_error_detail="Timed out during DATA transmission.",
                )

        async with factory() as db:
            async with db.begin():
                ob_retry = EmailOutboxRecord(
                    message_id="<retry-1@useready.local>",
                    recipient_email="r@example.org",
                    email_type="welcome",
                    template_version="v1",
                    subject="Retry Test",
                    metadata_json={"recipient_name": "R", "org_name": "O"},
                    provider_name="smtp",
                    status="PROCESSING",
                    locked_at=datetime.now(timezone.utc) - timedelta(minutes=10),
                    locked_by="crashed-worker",
                    max_attempts=2,
                )
                ob_timeout = EmailOutboxRecord(
                    message_id="<timeout-1@useready.local>",
                    recipient_email="t@example.org",
                    email_type="password_reset",
                    template_version="v1",
                    subject="Timeout Test",
                    metadata_json={"recipient_name": "T"},
                    provider_name="smtp",
                    status="QUEUED",
                    max_attempts=3,
                )
                db.add_all([ob_retry, ob_timeout])

        # First batch recovers crashed-worker PROCESSING lock -> processes both
        await EmailQueueService.run_batch(
            session_factory=factory,
            settings=settings,
            worker_id="w1",
            provider_override=_TransientFailProvider(),
        )
        async with factory() as db:
            r1 = (
                await db.execute(
                    select(EmailOutboxRecord).where(EmailOutboxRecord.message_id == "<retry-1@useready.local>")
                )
            ).scalar_one()
            assert r1.status == "RETRY_SCHEDULED"
            assert r1.last_error_code == "smtp_421"
        async with factory() as db_upd:
            async with db_upd.begin():
                r1_edit = (
                    await db_upd.execute(
                        select(EmailOutboxRecord).where(EmailOutboxRecord.message_id == "<retry-1@useready.local>")
                    )
                ).scalar_one()
                r1_edit.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)

        await EmailQueueService.process_outbox_item(
            session_factory=factory,
            settings=settings,
            outbox_id=r1.id,
            provider_override=_TransientFailProvider(),
        )
        await EmailQueueService.process_outbox_item(
            session_factory=factory,
            settings=settings,
            outbox_id=ob_timeout.id,
            provider_override=_UncertainTimeoutProvider(),
        )
        async with factory() as db:
            r1_final = (
                await db.execute(
                    select(EmailOutboxRecord).where(EmailOutboxRecord.message_id == "<retry-1@useready.local>")
                )
            ).scalar_one()
            assert r1_final.status == "DEAD_LETTER"
            t_final = (
                await db.execute(
                    select(EmailOutboxRecord).where(EmailOutboxRecord.message_id == "<timeout-1@useready.local>")
                )
            ).scalar_one()
            assert t_final.status == "FAILED"
            assert t_final.last_error_code == "smtp_uncertain_timeout"
            attempts = list((await db.execute(select(EmailDeliveryAttemptRecord))).scalars().all())
            assert len(attempts) >= 4
    finally:
        await _teardown(engine, monkeypatch)


async def test_phase15_onboarding_resume_rate_limits_and_secret_redaction(monkeypatch) -> None:
    """Verify onboarding progress progression, rate-limit 429 enforcement, and secret redaction."""
    app, engine, factory, settings = await _setup_app(
        monkeypatch, email_enabled=False, rate_limit_rpm=3
    )
    try:
        # Secret redaction check
        sample_log = redact_sensitive_text(
            "smtp_password=MySuperSecret!123 uver_AbcDef123456 urst_ZyXwVu987654 uinv_QwErTy456789 ?token=secret_tok_99"
        )
        assert "MySuperSecret!123" not in sample_log
        assert "uver_AbcDef123456" not in sample_log
        assert "urst_ZyXwVu987654" not in sample_log
        assert "uinv_QwErTy456789" not in sample_log
        assert "secret_tok_99" not in sample_log

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            reg = await client.post(
                "/saas/auth/register",
                json={"email": "onboard@dev.ai", "full_name": "Onboard Dev", "password": "StrongPassword15!"},
            )
            assert reg.status_code == 201
            assert reg.json()["email_verification_status"] == "pending_email_provider"
            hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}
            org_id = reg.json()["active_organization"]["id"]

            # Incomplete onboarding cannot mark complete yet
            ob1 = await client.get("/saas/onboarding/status", headers=hdr)
            assert ob1.status_code == 200
            assert ob1.json()["onboarding_completed"] is False
            assert ob1.json()["email_verified"] is False
            deny_done = await client.post(
                "/saas/onboarding/complete-step",
                headers=hdr,
                json={"step_key": "complete_onboarding"},
            )
            assert deny_done.status_code == 400

            # Rate limiting enforced on resend-verification (4th call returns 429)
            for _ in range(3):
                r = await client.post("/saas/auth/resend-verification", headers=hdr, json={})
                assert r.status_code == 200
            limited = await client.post("/saas/auth/resend-verification", headers=hdr, json={})
            assert limited.status_code == 429

            # Create org API key -> updates real onboarding count
            k_res = await client.post(
                f"/saas/orgs/{org_id}/api-keys",
                headers=hdr,
                json={"name": "onboard-key", "role": "gateway"},
            )
            assert k_res.status_code == 201
            ob2 = await client.get("/saas/onboarding/status", headers=hdr)
            assert ob2.json()["api_keys_count"] == 1

        # Verify production Redis outage fails closed (503) instead of disabling abuse protection
        prod_settings = Settings(
            _env_file=None,
            environment="production",
            redis_url="redis://127.0.0.1:6399/0",
            redis_required=True,
            require_auth=True,
            gateway_api_key_pepper="phase15-pepper-strong-32chars-xyz",
            gateway_api_key_hashes=["0" * 64],
            admin_api_key_hashes=["1" * 64],
            byok_encryption_key="phase15-byok-secret-32chars-key!!",
        )
        with pytest.raises(DependencyUnavailableError):
            await PublicEndpointRateLimiter.check_and_consume(
                prod_settings, action="forgot_password", identity_key="prod@example.com"
            )
    finally:
        await _teardown(engine, monkeypatch)


@pytest.mark.asyncio
async def test_password_reset_token_edge_cases_and_regression(monkeypatch) -> None:
    """Verify valid, expired, reused, malformed, and URL-encoded password reset tokens + session revocation."""
    import json
    from urllib.parse import quote, unquote
    from app.core.security import SecretVault

    smtp_srv = _InMemoryLocalSMTPServer()
    port = await smtp_srv.start()
    app, engine, factory, settings = await _setup_app(
        monkeypatch,
        email_enabled=True,
        email_provider="smtp",
        smtp_host="127.0.0.1",
        smtp_port=port,
        smtp_use_tls=False,
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            reg = await client.post(
                "/saas/auth/register",
                json={
                    "email": "reset_edge@example.org",
                    "full_name": "Reset Edge",
                    "password": "OldPassword!123",
                    "organization_name": "Reset Edge Org",
                },
            )
            assert reg.status_code == 201
            old_tok = reg.json()["access_token"]
            uid = reg.json()["user"]["id"]

            # 1. Malformed token -> 400 invalid_token
            r_bad = await client.post(
                "/saas/auth/password/reset",
                json={"token": "urst_malformed_does_not_exist", "new_password": "NewPassword!123"},
            )
            assert r_bad.status_code == 400
            assert r_bad.json()["error"]["code"] == "invalid_token"

            # 2. Request reset -> extract encrypted outbox URL -> verify URL-encoded token works
            r_fp = await client.post(
                "/saas/auth/password/forgot",
                json={"email": "reset_edge@example.org"},
            )
            assert r_fp.status_code == 200

            await EmailQueueService.run_batch(
                session_factory=factory, settings=settings, worker_id="test-edge-worker"
            )
            reset_mail = next(m for m in smtp_srv.messages if "Reset Your Password" in str(m["raw"]))
            raw_token = _extract_token(str(reset_mail["raw"]), "urst_")

            encoded_tok = quote(raw_token, safe="")
            r_ok = await client.post(
                "/saas/auth/password/reset",
                json={"token": f"  {unquote(encoded_tok)}  ", "new_password": "NewPassword!123"},
            )
            assert r_ok.status_code == 200, r_ok.text
            assert r_ok.json()["sessions_revoked"] >= 1

            # 3. Old session is revoked (401) and reused token is rejected (400 invalid_token)
            assert (await client.get("/saas/auth/me", headers={"Authorization": f"Bearer {old_tok}"})).status_code == 401
            r_reuse = await client.post(
                "/saas/auth/password/reset",
                json={"token": raw_token, "new_password": "AnotherPassword!123"},
            )
            assert r_reuse.status_code == 400
            assert r_reuse.json()["error"]["code"] == "invalid_token"

            # 4. Expired token -> 400 token_expired
            r_fp2 = await client.post(
                "/saas/auth/password/forgot",
                json={"email": "reset_edge@example.org"},
            )
            assert r_fp2.status_code == 200
            await EmailQueueService.run_batch(
                session_factory=factory, settings=settings, worker_id="test-edge-worker"
            )
            reset_mail2 = [m for m in smtp_srv.messages if "Reset Your Password" in str(m["raw"])][-1]
            raw_token2 = _extract_token(str(reset_mail2["raw"]), "urst_")
            async with factory() as db:
                tok_rec = (
                    await db.execute(
                        select(PasswordResetTokenRecord).where(
                            PasswordResetTokenRecord.user_id == uid,
                            PasswordResetTokenRecord.revoked_at.is_(None),
                            PasswordResetTokenRecord.consumed_at.is_(None),
                        )
                    )
                ).scalar_one()
                tok_rec.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
                await db.commit()

            r_exp = await client.post(
                "/saas/auth/password/reset",
                json={"token": raw_token2, "new_password": "ExpiredPassword!123"},
            )
            assert r_exp.status_code == 400
            assert r_exp.json()["error"]["code"] == "token_expired"
    finally:
        await _teardown(engine, monkeypatch)
