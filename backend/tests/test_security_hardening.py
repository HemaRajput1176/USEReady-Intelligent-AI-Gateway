"""Phase 8 security hardening tests: RBAC, API keys, SSRF, size limits, CORS, headers, and redaction."""

import socket

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.core.exceptions import ProviderConfigurationError
from app.core.logging import redact_sensitive_text
from app.core.security import hash_api_key, validate_outbound_url
from app.db import session as db_session_module
from app.db.base import Base
from app.main import create_app
from app.providers.adapters import AdapterType, AdapterValidator, OpenAICompatibleFreeAdapter, ProtocolType
from app.providers.execution import (
    OllamaExecutionAdapter,
    OpenAICompatibleExecutionAdapter,
    ProviderExecutionRequest,
    ProviderExecutor,
    ProviderMessageInput,
)
from app.providers.ollama import DiscoveryFetchError, OllamaProvider


def test_rbac_and_admin_endpoint_lockdown() -> None:
    """Enforce 401 for missing/invalid keys and 403 for non-admin gateway keys on all /admin/* endpoints."""
    pepper = "phase8-strong-test-pepper-1234"
    gw_hash = hash_api_key("gw_standard_user_token", pepper=pepper)
    admin_hash = hash_api_key("gw_privileged_admin_token", pepper=pepper)

    settings = Settings(
        _env_file=None,
        environment="test",
        require_gateway_api_key=True,
        require_admin_api_key=True,
        gateway_api_key_hashes=[gw_hash],
        admin_api_key_hashes=[admin_hash],
        gateway_api_key_pepper=pepper,
    )
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings

    admin_get_routes = [
        "/admin/providers",
        "/admin/models",
        "/admin/discovery/status",
        "/admin/discovery/history",
        "/admin/quotas",
        "/admin/rate-limits",
        "/admin/circuit-breakers",
        "/admin/circuit-breakers/groq",
        "/admin/api-keys",
        "/admin/audit-logs",
    ]

    with TestClient(app) as client:
        # Anonymous & forged token rejected
        for path in admin_get_routes:
            assert client.get(path).status_code == 401
            assert (
                client.get(path, headers={"Authorization": "Bearer wrong_key"}).status_code
                == 401
            )

        # Standard gateway key rejected (403) on ALL admin GET and POST endpoints
        gw_hdr = {"Authorization": "Bearer gw_standard_user_token"}
        for path in admin_get_routes:
            resp = client.get(path, headers=gw_hdr)
            assert resp.status_code == 403, f"Expected 403 on {path}, got {resp.status_code}"
            assert resp.json()["error"]["code"] == "forbidden"

        assert client.post("/admin/discovery/refresh", headers=gw_hdr).status_code == 403
        assert (
            client.post("/admin/circuit-breakers/groq/reset", headers=gw_hdr).status_code == 403
        )
        assert (
            client.post(
                "/admin/api-keys",
                headers=gw_hdr,
                json={"name": "unauthorized", "role": "gateway"},
            ).status_code
            == 403
        )

        # Admin key succeeds on admin telemetry
        adm_hdr = {"Authorization": "Bearer gw_privileged_admin_token"}
        for path in admin_get_routes:
            assert client.get(path, headers=adm_hdr).status_code == 200


async def test_virtual_api_key_lifecycle_masking_and_revocation(monkeypatch) -> None:
    """Verify DB virtual API key issuance (shown once), masking, RBAC, audit logs, and immediate revocation."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(db_session_module, "_engine", engine)
    monkeypatch.setattr(db_session_module, "_session_factory", factory)

    pepper = "phase8-virtual-key-pepper-99"
    bootstrap_admin = "bootstrap_admin_secret_001"
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url="sqlite+aiosqlite:///:memory:",
        require_gateway_api_key=True,
        require_admin_api_key=True,
        admin_api_key_hashes=[hash_api_key(bootstrap_admin, pepper=pepper)],
        gateway_api_key_pepper=pepper,
    )
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    admin_hdr = {"Authorization": f"Bearer {bootstrap_admin}"}

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            create_resp = await client.post(
                "/admin/api-keys",
                headers=admin_hdr,
                json={"name": "client-app-1", "role": "gateway", "rpm_limit": 10},
            )
            assert create_resp.status_code == 201
            created = create_resp.json()
            raw_key = created["api_key"]
            key_id = created["item"]["key_id"]
            assert raw_key.startswith("ugw_")
            assert "..." in created["item"]["key_prefix"]
            assert raw_key not in created["item"]["key_prefix"]

            # List endpoint masks keys and never leaks plaintext or digest
            list_resp = await client.get("/admin/api-keys", headers=admin_hdr)
            assert list_resp.status_code == 200
            assert raw_key not in list_resp.text
            assert hash_api_key(raw_key, pepper=pepper) not in list_resp.text

            # Issued gateway key accesses /v1/requests cleanly, blocked on /admin/*
            gw_hdr = {"Authorization": f"Bearer {raw_key}"}
            assert (await client.get("/v1/requests", headers=gw_hdr)).status_code == 200
            assert (await client.get("/admin/api-keys", headers=gw_hdr)).status_code == 403

            # Revoke key immediately
            rev_resp = await client.post(
                f"/admin/api-keys/{key_id}/revoke", headers=admin_hdr
            )
            assert rev_resp.status_code == 200
            assert rev_resp.json()["revoked"] is True
            assert rev_resp.json()["audit_persisted"] is True
            assert rev_resp.json()["item"]["is_active"] is False

            # Revoked key must fail with 401
            assert (await client.get("/v1/requests", headers=gw_hdr)).status_code == 401

            # Audit log contains create_api_key and revoke_api_key
            audit_resp = await client.get("/admin/audit-logs", headers=admin_hdr)
            assert audit_resp.status_code == 200
            actions = [item["action"] for item in audit_resp.json()["items"]]
            assert "create_api_key" in actions
            assert "revoke_api_key" in actions
    finally:
        await engine.dispose()
        monkeypatch.setattr(db_session_module, "_engine", None)
        monkeypatch.setattr(db_session_module, "_session_factory", None)


async def test_ssrf_url_validation_and_redirect_blocking(monkeypatch) -> None:
    """Block private IPs, localhost, cloud metadata, DNS rebinding, and HTTP redirects."""
    blocked_hosted_urls = [
        "http://169.254.169.254/latest/meta-data/",
        "https://169.254.169.254/latest/meta-data/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "https://localhost:8000/v1",
        "https://127.0.0.1:8000/v1",
        "https://[::1]:8000/v1",
        "https://10.0.0.5/v1",
        "https://172.16.0.10/v1",
        "https://192.168.1.50/v1",
        "https://user:secret@api.groq.com/openai/v1",
        "http://api.groq.com/openai/v1",
    ]
    for bad_url in blocked_hosted_urls:
        ok, _ = validate_outbound_url(bad_url, allow_local=False, resolve_dns=False)
        assert not ok, f"Expected SSRF validator to block {bad_url}"
        res = AdapterValidator.validate(
            adapter_type=AdapterType.OPENAI_COMPATIBLE,
            protocol=ProtocolType.OPENAI_CHAT,
            base_url=bad_url,
            auth_required=True,
            has_credential=True,
            requires_billing=False,
            zero_paid_api_policy=True,
        )
        assert not res.valid

    # Local Ollama allows localhost/127.0.0.1/host.docker.internal but strictly blocks metadata IPs & 0.0.0.0
    assert validate_outbound_url("http://127.0.0.1:11434", allow_local=True)[0]
    assert validate_outbound_url("http://host.docker.internal:11434", allow_local=True)[0]
    assert not validate_outbound_url("http://169.254.169.254", allow_local=True)[0]
    assert not validate_outbound_url("http://0.0.0.0:11434", allow_local=True)[0]

    ollama_ssrf = OllamaProvider(base_url="http://169.254.169.254")
    assert (await ollama_ssrf.check_health_detail()).error == "BlockedBySSRFPolicy"
    with pytest.raises(DiscoveryFetchError):
        await ollama_ssrf.discover_catalog()

    ollama_exec_ssrf = OllamaExecutionAdapter(base_url="http://169.254.169.254")
    with pytest.raises(ProviderConfigurationError):
        await ollama_exec_ssrf.execute_chat(
            ProviderExecutionRequest(
                provider_slug="ollama",
                model_id="qwen2.5:0.5b",
                messages=(ProviderMessageInput(role="user", content="hi"),),
                temperature=0.0,
                max_tokens=8,
                timeout_seconds=5.0,
                request_id="req-ssrf-ollama",
            )
        )

    # DNS rebinding simulation returning private IP 10.0.0.42
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.42", 443))
        ],
    )
    ok_dns, reason_dns = validate_outbound_url(
        "https://evil-rebind.example.com/v1", allow_local=False, resolve_dns=True
    )
    assert not ok_dns and "restricted private" in (reason_dns or "")

    # Restore real DNS for redirect test below using monkeypatch undo / direct clean adapter
    monkeypatch.undo()

    # Unsafe 302 redirect blocking (follow_redirects=False + _guard_no_redirect)
    class _RedirectClient:
        def __init__(self, *args, **kwargs) -> None:  # type: ignore[no-untyped-def]
            assert kwargs.get("follow_redirects") is False

        async def __aenter__(self):  # type: ignore[no-untyped-def]
            return self

        async def __aexit__(self, *args) -> None:  # type: ignore[no-untyped-def]
            return None

        async def post(self, url: str, **kwargs) -> httpx.Response:  # type: ignore[no-untyped-def]
            req = httpx.Request("POST", url)
            return httpx.Response(
                302,
                headers={"Location": "http://169.254.169.254/latest/meta-data/"},
                request=req,
            )

        async def get(self, url: str, **kwargs) -> httpx.Response:  # type: ignore[no-untyped-def]
            req = httpx.Request("GET", url)
            return httpx.Response(
                302,
                headers={"Location": "http://169.254.169.254/latest/meta-data/"},
                request=req,
            )

    monkeypatch.setattr(httpx, "AsyncClient", _RedirectClient)
    exec_adapter = OpenAICompatibleExecutionAdapter(
        provider_slug="groq",
        base_url="https://api.groq.com/openai/v1",
        api_key="test-key",
        allowed_free_models=("openai/gpt-oss-20b",),
        verified_free_tier=True,
    )
    with pytest.raises(ProviderConfigurationError):
        await ProviderExecutor.execute(
            exec_adapter,
            ProviderExecutionRequest(
                provider_slug="groq",
                model_id="openai/gpt-oss-20b",
                messages=(ProviderMessageInput(role="user", content="hi"),),
                temperature=0.0,
                max_tokens=8,
                timeout_seconds=5.0,
                request_id="req-redirect-ssrf",
            ),
        )

    disc_adapter = OpenAICompatibleFreeAdapter(
        name="groq",
        display_name="Groq",
        base_url="https://api.groq.com/openai/v1",
        api_key="test-key",
    )
    assert await disc_adapter.health_check() is False


def test_request_body_size_limit_security_headers_and_redaction() -> None:
    """Enforce direct backend 413 body limit, security headers, header ID sanitization, and redaction."""
    settings = Settings(
        _env_file=None,
        environment="test",
        max_request_body_bytes=2048,
        cors_origins=["http://127.0.0.1:3000"],
    )
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings

    with TestClient(app) as client:
        ok_resp = client.get(
            "/health",
            headers={"X-Request-ID": "bad\r\ninjected-log-line"},
        )
        assert ok_resp.status_code == 200
        assert "\r" not in ok_resp.headers["X-Request-ID"]
        assert ok_resp.headers.get("X-Content-Type-Options") == "nosniff"
        assert ok_resp.headers.get("X-Frame-Options") == "DENY"
        assert ok_resp.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"

        # Exceeds 2048-byte cap cleanly on direct backend request
        oversized_resp = client.post(
            "/v1/chat/completions",
            json={
                "model": "qwen2.5:0.5b",
                "messages": [{"role": "user", "content": "A" * 3000}],
            },
        )
        assert oversized_resp.status_code == 413
        assert oversized_resp.json()["error"]["code"] == "payload_too_large"
        assert oversized_resp.headers.get("Cache-Control") == "no-store"

        # CORS strict origin enforcement
        allowed_cors = client.options(
            "/v1/chat/completions",
            headers={
                "Origin": "http://127.0.0.1:3000",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Authorization,Content-Type,X-Correlation-ID",
            },
        )
        assert allowed_cors.headers.get("access-control-allow-origin") == "http://127.0.0.1:3000"
        assert allowed_cors.headers.get("access-control-allow-credentials") is None

        blocked_cors = client.options(
            "/v1/chat/completions",
            headers={
                "Origin": "https://evil.example.com",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert blocked_cors.headers.get("access-control-allow-origin") is None

    # Redaction covers Bearer, gsk_, ugw_, x-api-key, and DB credentials
    leaked = (
        "Bearer my_secret_token gsk_testsecret99999 ugw_virtualkey12345 "
        "x-api-key=rawsecret postgres://user:pass123@db:5432/app"
    )
    masked = redact_sensitive_text(leaked)
    for secret in ("my_secret_token", "gsk_testsecret99999", "ugw_virtualkey12345", "rawsecret", "pass123"):
        assert secret not in masked


def test_production_security_defaults_and_docs_lockdown() -> None:
    """Reject insecure auth/CORS settings in production and disable /docs & /openapi.json by default."""
    with pytest.raises(ValueError):
        create_app(Settings(_env_file=None, environment="production"))

    with pytest.raises(ValueError):
        create_app(
            Settings(
                _env_file=None,
                environment="production",
                require_gateway_api_key=True,
                require_admin_api_key=True,
                gateway_api_key_hashes=["a" * 64],
                admin_api_key_hashes=["b" * 64],
                gateway_api_key_pepper="strong-production-pepper-123",
                cors_origins=["*"],
            )
        )

    prod_app = create_app(
        Settings(
            _env_file=None,
            environment="production",
            require_gateway_api_key=True,
            require_admin_api_key=True,
            gateway_api_key_hashes=["a" * 64],
            admin_api_key_hashes=["b" * 64],
            gateway_api_key_pepper="strong-production-pepper-123",
            cors_origins=["https://gateway.example.com"],
        )
    )
    with TestClient(prod_app) as prod_client:
        assert prod_client.get("/docs").status_code == 404
        assert prod_client.get("/openapi.json").status_code == 404


def test_require_auth_flag_and_production_bypass_prevention() -> None:
    """Verify REQUIRE_AUTH=true locks down gateway + admin routes and production rejects REQUIRE_AUTH=false."""
    pepper = "strong-production-pepper-12345"
    gw_hash = hash_api_key("gw_prod_token_123", pepper=pepper)
    admin_hash = hash_api_key("adm_prod_token_456", pepper=pepper)

    # Explicit REQUIRE_AUTH=false cannot bypass production security even with hashes provided
    with pytest.raises(ValueError):
        create_app(
            Settings(
                _env_file=None,
                environment="production",
                require_auth=False,
                gateway_api_key_hashes=[gw_hash],
                admin_api_key_hashes=[admin_hash],
                gateway_api_key_pepper=pepper,
                cors_origins=["https://gateway.example.com"],
            )
        )

    settings = Settings(
        _env_file=None,
        environment="production",
        require_auth=True,
        gateway_api_key_hashes=[gw_hash],
        admin_api_key_hashes=[admin_hash],
        gateway_api_key_pepper=pepper,
        cors_origins=["https://gateway.example.com"],
    )
    assert settings.require_gateway_api_key is True
    assert settings.require_admin_api_key is True

    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app) as client:
        assert client.get("/admin/api-keys").status_code == 401
        assert (
            client.get(
                "/admin/api-keys",
                headers={"Authorization": "Bearer gw_prod_token_123"},
            ).status_code
            == 403
        )
        assert (
            client.get(
                "/admin/api-keys",
                headers={"Authorization": "Bearer adm_prod_token_456"},
            ).status_code
            == 200
        )
        assert (
            client.get(
                "/v1/usage",
                headers={"Authorization": "Bearer gw_prod_token_123"},
            ).status_code
            == 200
        )


async def test_stage2_expiry_malformed_headers_escalation_and_prod_validation(
    monkeypatch,
) -> None:
    """Verify malformed auth headers, expired key rejection, no privilege escalation, and strict prod digest checks."""
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import select
    from app.models.api_key import ApiKeyRecord

    pepper = "stage2-strong-production-pepper-42"
    gw_hash = hash_api_key("gw_prod_hash_ok", pepper=pepper)
    adm_hash = hash_api_key("adm_prod_hash_ok", pepper=pepper)

    # 1. Production rejects DEBUG=true, empty/bad CORS, and malformed/non-hex digests
    invalid_prod_configs = [
        dict(
            environment="production",
            require_auth=True,
            debug=True,
            gateway_api_key_hashes=[gw_hash],
            admin_api_key_hashes=[adm_hash],
            gateway_api_key_pepper=pepper,
            cors_origins=["https://gateway.example.com"],
        ),
        dict(
            environment="production",
            require_auth=True,
            gateway_api_key_hashes=[gw_hash],
            admin_api_key_hashes=[adm_hash],
            gateway_api_key_pepper=pepper,
            cors_origins=[],
        ),
        dict(
            environment="production",
            require_auth=True,
            gateway_api_key_hashes=[gw_hash],
            admin_api_key_hashes=[adm_hash],
            gateway_api_key_pepper=pepper,
            cors_origins=["ftp://invalid.example.com"],
        ),
        dict(
            environment="production",
            require_auth=True,
            gateway_api_key_hashes=["not_a_64_char_sha256_hex_digest"],
            admin_api_key_hashes=[adm_hash],
            gateway_api_key_pepper=pepper,
            cors_origins=["https://gateway.example.com"],
        ),
        dict(
            environment="production",
            require_auth=True,
            gateway_api_key_hashes=[gw_hash],
            admin_api_key_hashes=["z" * 64],
            gateway_api_key_pepper=pepper,
            cors_origins=["https://gateway.example.com"],
        ),
    ]
    for kwargs in invalid_prod_configs:
        with pytest.raises(ValueError):
            create_app(Settings(_env_file=None, **kwargs))

    # 2. Expired key handling, malformed headers, >50 active keys scaling, and zero privilege escalation
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(db_session_module, "_engine", engine)
    monkeypatch.setattr(db_session_module, "_session_factory", factory)

    admin_token = "adm_stage2_bootstrap_secret"
    gw_token = "gw_stage2_standard_secret"
    expired_token = "gw_stage2_expired_secret"

    async with factory() as session:
        async with session.begin():
            # Seed 55 gateway keys + 1 expired admin key + 1 expired gateway key + 1 active admin key
            for idx in range(55):
                raw_bulk = f"gw_bulk_{idx}"
                session.add(
                    ApiKeyRecord(
                        key_id=f"key_bulk_{idx:03d}",
                        name=f"bulk-gw-{idx}",
                        key_hash=hash_api_key(raw_bulk, pepper=pepper),
                        key_prefix=f"gw_bulk_...{idx:03d}",
                        role="gateway",
                        is_active=True,
                        created_by="seed",
                    )
                )
            session.add(
                ApiKeyRecord(
                    key_id="key_gw_std",
                    name="std-gw",
                    key_hash=hash_api_key(gw_token, pepper=pepper),
                    key_prefix="gw_stage2...cret",
                    role="gateway",
                    is_active=True,
                    created_by="seed",
                )
            )
            session.add(
                ApiKeyRecord(
                    key_id="key_exp_gw",
                    name="expired-gw",
                    key_hash=hash_api_key(expired_token, pepper=pepper),
                    key_prefix="gw_stage2...pired",
                    role="gateway",
                    is_active=True,
                    created_by="seed",
                    expires_at=datetime.now(timezone.utc) - timedelta(hours=1),
                )
            )
            session.add(
                ApiKeyRecord(
                    key_id="key_exp_adm",
                    name="expired-adm",
                    key_hash=hash_api_key("adm_expired_secret", pepper=pepper),
                    key_prefix="adm_expi...cret",
                    role="admin",
                    is_active=True,
                    created_by="seed",
                    expires_at=datetime.now(timezone.utc) - timedelta(minutes=5),
                )
            )
            session.add(
                ApiKeyRecord(
                    key_id="key_adm_active",
                    name="active-adm",
                    key_hash=hash_api_key(admin_token, pepper=pepper),
                    key_prefix="adm_stag...cret",
                    role="admin",
                    is_active=True,
                    created_by="seed",
                )
            )

    settings = Settings(
        _env_file=None,
        environment="test",
        database_url="sqlite+aiosqlite:///:memory:",
        gateway_api_key_pepper=pepper,
    )
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            # Malformed headers rejected with 401
            for hdr in (
                {"Authorization": "Basic dXNlcjpwYXNz"},
                {"Authorization": "Bearer   "},
                {"Authorization": "Token abc123"},
            ):
                assert (await client.get("/v1/requests", headers=hdr)).status_code == 401

            # Expired gateway & expired admin keys rejected with 401
            assert (
                await client.get(
                    "/v1/requests",
                    headers={"Authorization": f"Bearer {expired_token}"},
                )
            ).status_code == 401
            assert (
                await client.get(
                    "/admin/api-keys",
                    headers={"Authorization": "Bearer adm_expired_secret"},
                )
            ).status_code == 401

            # Active admin key (>50 bulk keys present) still detected via any_active_admin_keys_exist() -> anonymous admin rejected
            assert (await client.get("/admin/api-keys")).status_code == 403

            # Privilege escalation attempt: gateway key cannot create admin key or read audit logs
            gw_hdr = {"Authorization": f"Bearer {gw_token}"}
            esc = await client.post(
                "/admin/api-keys",
                headers=gw_hdr,
                json={"name": "escalated", "role": "admin"},
            )
            assert esc.status_code == 403
            assert esc.json()["error"]["code"] == "forbidden"
            assert (await client.get("/admin/audit-logs", headers=gw_hdr)).status_code == 403

            # Valid admin key creates an expiring key and confirms audit persistence + no-store header
            adm_hdr = {"Authorization": f"Bearer {admin_token}"}
            issued = await client.post(
                "/admin/api-keys",
                headers=adm_hdr,
                json={"name": "expiring-key", "role": "gateway", "expires_in_days": 7},
            )
            assert issued.status_code == 201
            assert issued.headers.get("cache-control") == "no-store"
            assert issued.json()["item"]["expires_at"] is not None

        # Verify expired admin key alone does not count as active admin key
        async with factory() as check_session:
            active_adm = (
                await check_session.execute(
                    select(ApiKeyRecord).where(ApiKeyRecord.key_id == "key_adm_active")
                )
            ).scalar_one()
            active_adm.is_active = False
            await check_session.commit()

            from app.repositories.api_key_repository import ApiKeyRepository

            repo = ApiKeyRepository(check_session)
            assert await repo.any_active_admin_keys_exist() is False
    finally:
        await engine.dispose()
        monkeypatch.setattr(db_session_module, "_engine", None)
        monkeypatch.setattr(db_session_module, "_session_factory", None)


def test_stage4_structured_logging_redacts_secrets_and_urls() -> None:
    """Verify StructuredJsonFormatter strips API keys, Redis/Postgres URL passwords, and secrets."""
    import json
    import logging
    from app.core.logging import StructuredJsonFormatter

    formatter = StructuredJsonFormatter()
    record = logging.LogRecord(
        name="gateway.stage4.test",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg=(
            "Auth failure Bearer topsecret.jwt.val REDIS_PASSWORD=redispass123 "
            "redis://:redispass123@redis:6379/0 "
            "postgresql+asyncpg://app:pgpass456@postgres:5432/llm_gateway "
            "gsk_stage4secret987654"
        ),
        args=(),
        exc_info=None,
    )
    rendered = formatter.format(record)
    parsed = json.loads(rendered)
    assert parsed["logger"] == "gateway.stage4.test"
    for leaked in ("topsecret.jwt.val", "redispass123", "pgpass456", "gsk_stage4secret987654"):
        assert leaked not in rendered
