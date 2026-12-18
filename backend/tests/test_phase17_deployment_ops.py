"""Phase 17 tests: /ready 200/503 semantics, TrustedHostMiddleware, /saas no-store, and production fail-closed checks."""

from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings, get_settings
from app.core.security import hash_api_key
from app.main import create_app


def test_ready_endpoint_returns_200_and_503_on_degraded_dependencies(monkeypatch) -> None:
    """Verify GET /ready reflects dependency health accurately with HTTP 200/503 and zero secrets."""
    ok_settings = Settings(
        _env_file=None,
        environment="test",
        database_url=None,
        redis_url=None,
        redis_required=False,
        billing_mode="sandbox",
        billing_live_payments_enabled=False,
        zero_paid_api_policy=True,
        allow_paid_providers=False,
    )
    ok_app = create_app(ok_settings)
    ok_app.dependency_overrides[get_settings] = lambda: ok_settings

    with TestClient(ok_app) as client:
        resp = client.get("/ready")
        assert resp.status_code == 200
        body = resp.json()
        assert body["ready"] is True
        assert body["status"] == "ready"
        assert body["policy"]["zero_paid_api_policy"] is True
        assert body["operations"]["billing_mode"] == "sandbox"
        assert body["operations"]["live_payments_enabled"] is False
        assert "password" not in resp.text.lower()
        assert "secret" not in resp.text.lower()

    # Degraded when REDIS_REQUIRED=true and Redis is missing/unreachable -> 503
    degraded_settings = Settings(
        _env_file=None,
        environment="test",
        database_url=None,
        redis_url=None,
        redis_required=True,
    )
    degraded_app = create_app(degraded_settings)
    degraded_app.dependency_overrides[get_settings] = lambda: degraded_settings

    with TestClient(degraded_app) as client:
        r_fail = client.get("/ready")
        assert r_fail.status_code == 503
        assert r_fail.json()["ready"] is False
        assert r_fail.json()["status"] == "degraded"

    # Degraded when PostgreSQL probe fails -> 503 without leaking connection strings
    async def _fake_probe_db(_settings: Settings) -> tuple[bool, str | None]:
        return False, "OperationalError"

    monkeypatch.setattr("app.services.health_service.probe_database", _fake_probe_db)
    db_fail_settings = Settings(
        _env_file=None,
        environment="test",
        database_url="postgresql+asyncpg://user:supersecret@db:5432/llm_gateway",
        redis_url=None,
        redis_required=False,
    )
    db_fail_app = create_app(db_fail_settings)
    db_fail_app.dependency_overrides[get_settings] = lambda: db_fail_settings
    with TestClient(db_fail_app) as client:
        r_db_fail = client.get("/ready")
        assert r_db_fail.status_code == 503
        assert r_db_fail.json()["dependencies"]["postgresql"]["status"] == "unreachable"
        assert r_db_fail.json()["dependencies"]["postgresql"]["detail"] == "OperationalError"
        assert "supersecret" not in r_db_fail.text


def test_trusted_host_enforcement_and_production_config_guards() -> None:
    """Verify explicit TRUSTED_HOSTS blocks spoofed Host headers and prod rejects wildcards/weak secrets."""
    pepper = "phase17-strong-production-pepper-xyz"
    gw_hash = hash_api_key("gw_p17_token", pepper=pepper)
    adm_hash = hash_api_key("adm_p17_token", pepper=pepper)

    # Wildcard or empty explicit TRUSTED_HOSTS fails closed in production
    for bad_hosts in ([], ["*"]):
        with pytest.raises(ValueError, match="TRUSTED_HOSTS"):
            create_app(
                Settings(
                    _env_file=None,
                    environment="production",
                    require_auth=True,
                    gateway_api_key_hashes=[gw_hash],
                    admin_api_key_hashes=[adm_hash],
                    gateway_api_key_pepper=pepper,
                    cors_origins=["https://gateway.example.com"],
                    trusted_hosts=bad_hosts,
                )
            )

    # Weak explicit SAAS_SESSION_SECRET rejected in production
    with pytest.raises(ValueError, match="SAAS_SESSION_SECRET"):
        create_app(
            Settings(
                _env_file=None,
                environment="production",
                require_auth=True,
                gateway_api_key_hashes=[gw_hash],
                admin_api_key_hashes=[adm_hash],
                gateway_api_key_pepper=pepper,
                saas_session_secret="too-short",
                cors_origins=["https://gateway.example.com"],
                trusted_hosts=["gateway.example.com"],
            )
        )

    valid_prod = Settings(
        _env_file=None,
        environment="production",
        require_auth=True,
        gateway_api_key_hashes=[gw_hash],
        admin_api_key_hashes=[adm_hash],
        gateway_api_key_pepper=pepper,
        saas_session_secret="phase17-production-session-secret-32c!",
        byok_encryption_key="phase17-production-byok-secret-32char!",
        cors_origins=["https://gateway.example.com"],
        trusted_hosts=["gateway.example.com", "localhost"],
        billing_mode="sandbox",
        billing_live_payments_enabled=False,
        zero_paid_api_policy=True,
        allow_paid_providers=False,
    )
    prod_app = create_app(valid_prod)
    prod_app.dependency_overrides[get_settings] = lambda: valid_prod

    with TestClient(prod_app, base_url="https://gateway.example.com") as client:
        ok = client.get("/ready")
        assert ok.status_code == 200
        assert ok.headers["x-content-type-options"] == "nosniff"
        assert ok.headers["x-frame-options"] == "DENY"
        assert "strict-transport-security" not in ok.headers

        # /saas/* enforces Cache-Control: no-store
        saas_unauth = client.get("/saas/billing/overview")
        assert saas_unauth.status_code == 401
        assert saas_unauth.headers.get("cache-control") == "no-store"

        # Untrusted Host header rejected by TrustedHostMiddleware
        bad_host = client.get("/ready", headers={"Host": "evil.attacker.invalid"})
        assert bad_host.status_code == 400
