"""Phase 13 tests: AES-256-GCM SecretVault, key rotation, BYOK lifecycle, connection validation, routing, and tenant isolation."""

from datetime import datetime, timezone
import hashlib
import hmac
import base64
import secrets

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.v1.chat import get_chat_service
from app.core.config import Settings, get_settings
from app.core.logging import redact_sensitive_text
from app.core.security import SecretVault, hash_api_key
from app.db import session as db_session_module
from app.db.base import Base
from app.main import create_app
from app.models.audit import AdminAuditLog
from app.models.observability import GatewayRequest, ProviderAttempt
from app.models.registry import ModelRecord, ProviderRecord
from app.providers.adapters import AdapterType, ProtocolType
from app.providers.execution import (
    BaseExecutionAdapter,
    NormalizedCompletionResult,
    ProviderExecutionRequest,
)
from app.services.chat_service import ChatCompletionService
from app.services.gateway_service import GatewayService


async def _setup_app(monkeypatch, *, key_id: str = "k1", master_key: str = "phase13-aes256-master-key-32bytes!", prev_keys: dict[str, str] | None = None):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(db_session_module, "_engine", engine)
    monkeypatch.setattr(db_session_module, "_session_factory", factory)

    pepper = "phase13-test-pepper-strong-32chars"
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
        admin_api_key_hashes=[hash_api_key("plat_admin_13", pepper=pepper)],
        saas_session_secret="phase13-session-hmac-secret-32c!",
        byok_encryption_key=master_key,
        byok_encryption_key_id=key_id,
        byok_previous_encryption_keys=prev_keys or {},
        zero_paid_api_policy=True,
        allow_paid_providers=False,
        max_monthly_spend_usd=0.0,
        gemini_enabled=False,
    )
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    return app, engine, factory, settings


async def _teardown(engine, monkeypatch) -> None:
    monkeypatch.setattr(db_session_module, "_session_factory", None)
    monkeypatch.setattr(db_session_module, "_engine", None)
    await engine.dispose()


def _make_legacy_v1_envelope(secret_str: str, plaintext: str) -> str:
    """Build a legacy vault:v1 envelope to test zero-downtime key migration."""
    root = hashlib.sha256(secret_str.encode("utf-8")).digest()
    enc_key = hmac.new(root, b"byok-enc-v1", hashlib.sha256).digest()
    mac_key = hmac.new(root, b"byok-mac-v1", hashlib.sha256).digest()
    nonce = secrets.token_bytes(16)
    raw = plaintext.encode("utf-8")
    stream = hmac.new(enc_key, nonce + (0).to_bytes(4, "big"), hashlib.sha256).digest()
    if len(raw) > len(stream):
        stream += hmac.new(enc_key, nonce + (1).to_bytes(4, "big"), hashlib.sha256).digest()
    ct = bytes(a ^ b for a, b in zip(raw, stream[: len(raw)]))
    tag = hmac.new(mac_key, b"vault:v1:" + nonce + ct, hashlib.sha256).digest()
    b64u = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")
    return f"vault:v1:{b64u(nonce)}:{b64u(ct)}:{b64u(tag)}"


def test_secret_vault_aes256gcm_aad_rotation_and_v1_compat() -> None:
    """Verify AES-256-GCM encryption, HKDF separation, AAD tenant binding, tamper checks, rotation, and v2 redaction."""
    v_k1 = SecretVault("master-secret-k1-32bytes-minimum!", key_id="k1")
    secret_val = "gsk_phase13_secret_token_987654"
    aad_a = "org-alpha:groq"
    aad_b = "org-beta:groq"

    env1 = v_k1.encrypt(secret_val, aad=aad_a)
    env2 = v_k1.encrypt(secret_val, aad=aad_a)
    assert env1.startswith("vault:v2:k1:")
    assert env1 != env2  # Fresh CSPRNG nonce on every encryption
    assert secret_val not in env1
    assert v_k1.decrypt(env1, aad=aad_a) == secret_val
    assert not v_k1.needs_rotation(env1)

    # Cross-tenant AAD transplantation fails AES-GCM authentication
    with pytest.raises(ValueError):
        v_k1.decrypt(env1, aad=aad_b)

    # Tampered ciphertext/tag fails AES-GCM authentication
    parts = env1.split(":")
    tampered = ":".join(parts[:-1] + [("Z" if not parts[-1].startswith("Z") else "Y") + parts[-1][1:]])
    with pytest.raises(ValueError):
        v_k1.decrypt(tampered, aad=aad_a)

    # Wrong key fails decryption
    wrong_vault = SecretVault("completely-different-master-key!!", key_id="k1")
    with pytest.raises(ValueError):
        wrong_vault.decrypt(env1, aad=aad_a)

    # Multi-key rotation: k2 decrypts k1 + legacy v1, upgrades to k2 cleanly
    v_k2 = SecretVault(
        "master-secret-k2-rotated-32bytes!",
        key_id="k2",
        previous_keys={"k1": "master-secret-k1-32bytes-minimum!"},
    )
    assert v_k2.needs_rotation(env1)
    assert v_k2.decrypt(env1, aad=aad_a) == secret_val
    rotated = v_k2.rotate_envelope(env1, aad=aad_a)
    assert rotated.startswith("vault:v2:k2:")
    assert not v_k2.needs_rotation(rotated)
    assert v_k2.decrypt(rotated, aad=aad_a) == secret_val

    legacy_v1 = _make_legacy_v1_envelope("master-secret-k1-32bytes-minimum!", secret_val)
    assert v_k2.decrypt(legacy_v1, aad=aad_a) == secret_val
    upgraded = v_k2.rotate_envelope(legacy_v1, aad=aad_a)
    assert upgraded.startswith("vault:v2:k2:")

    # Log redaction strips vault:v2 envelopes cleanly
    assert "vault:v2:" not in redact_sensitive_text(f"leak={rotated}")


async def test_byok_lifecycle_validation_discovery_rotation_revocation_and_concurrency(
    monkeypatch,
) -> None:
    """Verify full BYOK lifecycle: save != connected, live probe (401/timeout/200), models, rotation, revocation, concurrency, audit."""
    app, engine, factory, settings = await _setup_app(monkeypatch, key_id="k1")
    probe_mode = {"mode": "auth_fail"}

    class _ProbeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb) -> None:
            return None

        async def get(self, url: str, headers=None, **kwargs) -> httpx.Response:
            req = httpx.Request("GET", url)
            if probe_mode["mode"] == "auth_fail":
                return httpx.Response(401, json={"error": "invalid api key"}, request=req)
            if probe_mode["mode"] == "timeout":
                raise httpx.ReadTimeout("upstream timed out", request=req)
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": "llama-3.1-8b-instant", "active": True},
                        {"id": "openai/gpt-oss-20b", "active": True},
                    ]
                },
                request=req,
            )

    real_async_client = httpx.AsyncClient
    monkeypatch.setattr("app.providers.adapters.httpx.AsyncClient", _ProbeClient)

    try:
        async with real_async_client(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            reg = await client.post(
                "/saas/auth/register",
                json={
                    "email": "byok-owner@acme.io",
                    "full_name": "BYOK Owner",
                    "password": "StrongPassword123!",
                    "organization_name": "BYOK Acme",
                },
            )
            org_id = reg.json()["active_organization"]["id"]
            hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}

            # 1. Create BYOK provider -> status must be pending_validation (never connected before real check!)
            saved = await client.post(
                f"/saas/orgs/{org_id}/providers",
                headers=hdr,
                json={
                    "provider_slug": "groq-custom",
                    "display_name": "Acme Groq BYOK",
                    "adapter_type": "openai_compatible",
                    "base_url": "https://api.groq.com/openai/v1",
                    "auth_required": True,
                    "credential": "gsk_initial_secret_value_1111",
                    "is_enabled": True,
                    "priority": 25,
                    "free_tier_eligible": True,
                    "requires_billing": False,
                },
            )
            assert saved.status_code == 200
            data = saved.json()
            cfg_id = data["id"]
            assert data["validation_status"] == "pending_validation"
            assert data["credential_version"] == 1
            assert data["encryption_key_id"] == "k1"
            assert data["credential_hint"] == "...1111"
            assert "gsk_initial_secret_value_1111" not in saved.text

            # 2. Optimistic concurrency conflict guard
            stale = await client.patch(
                f"/saas/orgs/{org_id}/providers/{cfg_id}",
                headers=hdr,
                json={"priority": 10, "expected_version": 999},
            )
            assert stale.status_code == 409

            # 3. Real validation checks: 401 auth_failed & timeout, then 200 connected + discovery
            val_auth = await client.post(
                f"/saas/orgs/{org_id}/providers/{cfg_id}/validate", headers=hdr
            )
            assert val_auth.status_code == 200
            assert val_auth.json()["reachable"] is False
            assert val_auth.json()["error_category"] == "auth_failed"
            assert val_auth.json()["validation_status"] == "validation_failed"

            probe_mode["mode"] = "timeout"
            val_to = await client.post(
                f"/saas/orgs/{org_id}/providers/{cfg_id}/validate", headers=hdr
            )
            assert val_to.status_code == 200
            assert val_to.json()["error_category"] == "timeout"

            probe_mode["mode"] = "ok"
            val_ok = await client.post(
                f"/saas/orgs/{org_id}/providers/{cfg_id}/validate", headers=hdr
            )
            assert val_ok.status_code == 200
            assert val_ok.json()["reachable"] is True
            assert val_ok.json()["validation_status"] == "connected"
            assert set(val_ok.json()["discovered_models"]) == {
                "llama-3.1-8b-instant",
                "openai/gpt-oss-20b",
            }

            # 4. Model selection validates against discovered models cleanly
            bad_mod = await client.put(
                f"/saas/orgs/{org_id}/providers/{cfg_id}/models",
                headers=hdr,
                json={"allowed_models": ["nonexistent-model"], "disabled_models": []},
            )
            assert bad_mod.status_code == 422

            good_mod = await client.put(
                f"/saas/orgs/{org_id}/providers/{cfg_id}/models",
                headers=hdr,
                json={
                    "allowed_models": ["llama-3.1-8b-instant"],
                    "disabled_models": ["openai/gpt-oss-20b"],
                },
            )
            assert good_mod.status_code == 200
            assert good_mod.json()["allowed_models"] == ["llama-3.1-8b-instant"]
            assert good_mod.json()["disabled_models"] == ["openai/gpt-oss-20b"]

            # 5. Credential rotation increments version & forces re-validation
            rot = await client.post(
                f"/saas/orgs/{org_id}/providers/{cfg_id}/rotate-credential",
                headers=hdr,
                json={"new_credential": "gsk_rotated_secret_value_2222"},
            )
            assert rot.status_code == 200
            assert rot.json()["credential_version"] == 2
            assert rot.json()["credential_hint"] == "...2222"
            assert rot.json()["validation_status"] == "pending_validation"
            assert "gsk_initial_secret_value_1111" not in rot.text
            assert "gsk_rotated_secret_value_2222" not in rot.text

            # 6. Revocation clears secret, sets revoked & disables provider, blocks re-enable
            rev = await client.post(
                f"/saas/orgs/{org_id}/providers/{cfg_id}/revoke-credential",
                headers=hdr,
            )
            assert rev.status_code == 200
            assert rev.json()["has_credential"] is False
            assert rev.json()["validation_status"] == "revoked"
            assert rev.json()["is_enabled"] is False

            reenable = await client.patch(
                f"/saas/orgs/{org_id}/providers/{cfg_id}",
                headers=hdr,
                json={"is_enabled": True},
            )
            assert reenable.status_code == 409

            # 7. Delete preserves immutable BYOK audit logs without secret values
            deleted = await client.delete(
                f"/saas/orgs/{org_id}/providers/{cfg_id}", headers=hdr
            )
            assert deleted.status_code == 204

            audits = await client.get(
                f"/saas/orgs/{org_id}/providers/audit-logs", headers=hdr
            )
            assert audits.status_code == 200
            actions = {item["action"] for item in audits.json()["items"]}
            assert {
                "saas.byok_provider.created",
                "saas.byok_provider.validated",
                "saas.byok_provider.models_updated",
                "saas.byok_provider.credential_replaced",
                "saas.byok_provider.credential_revoked",
                "saas.byok_provider.deleted",
            }.issubset(actions)
            assert "gsk_initial_secret_value_1111" not in audits.text
            assert "gsk_rotated_secret_value_2222" not in audits.text
    finally:
        await _teardown(engine, monkeypatch)


async def test_cross_tenant_byok_isolation_and_access_denied_audits(monkeypatch) -> None:
    """Ensure Org B and unauthorized Org A members cannot read/rotate/revoke/delete Org A providers."""
    app, engine, _factory, _settings = await _setup_app(monkeypatch)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            reg_a = await client.post(
                "/saas/auth/register",
                json={
                    "email": "sec-a@acme.io",
                    "full_name": "Sec A",
                    "password": "PasswordSec123!",
                    "organization_name": "Sec Alpha",
                },
            )
            reg_b = await client.post(
                "/saas/auth/register",
                json={
                    "email": "sec-b@beta.io",
                    "full_name": "Sec B",
                    "password": "PasswordSec123!",
                    "organization_name": "Sec Beta",
                },
            )
            org_a = reg_a.json()["active_organization"]["id"]
            hdr_a = {"Authorization": f"Bearer {reg_a.json()['access_token']}"}
            hdr_b = {"Authorization": f"Bearer {reg_b.json()['access_token']}"}

            saved = await client.post(
                f"/saas/orgs/{org_a}/providers",
                headers=hdr_a,
                json={
                    "provider_slug": "groq",
                    "display_name": "Alpha Private Groq",
                    "adapter_type": "openai_compatible",
                    "base_url": "https://api.groq.com/openai/v1",
                    "auth_required": True,
                    "credential": "gsk_alpha_private_secret_5555",
                    "is_enabled": True,
                    "free_tier_eligible": True,
                    "requires_billing": False,
                },
            )
            cfg_a = saved.json()["id"]

            # Every cross-tenant call from Org B returns 403 Forbidden
            assert (await client.get(f"/saas/orgs/{org_a}/providers", headers=hdr_b)).status_code == 403
            assert (await client.patch(f"/saas/orgs/{org_a}/providers/{cfg_a}", headers=hdr_b, json={"is_enabled": False})).status_code == 403
            assert (await client.post(f"/saas/orgs/{org_a}/providers/{cfg_a}/rotate-credential", headers=hdr_b, json={"new_credential": "hijack_secret"})).status_code == 403
            assert (await client.post(f"/saas/orgs/{org_a}/providers/{cfg_a}/revoke-credential", headers=hdr_b)).status_code == 403
            assert (await client.post(f"/saas/orgs/{org_a}/providers/{cfg_a}/validate", headers=hdr_b)).status_code == 403
            assert (await client.put(f"/saas/orgs/{org_a}/providers/{cfg_a}/models", headers=hdr_b, json={"allowed_models": [], "disabled_models": []})).status_code == 403
            assert (await client.delete(f"/saas/orgs/{org_a}/providers/{cfg_a}", headers=hdr_b)).status_code == 403
            assert (await client.get(f"/saas/orgs/{org_a}/providers/audit-logs", headers=hdr_b)).status_code == 403

            # Verify access_denied audit events were persisted under Org A
            audits = await client.get(
                f"/saas/orgs/{org_a}/providers/audit-logs", headers=hdr_a
            )
            assert any(i["action"] == "saas.byok_provider.access_denied" for i in audits.json()["items"])
    finally:
        await _teardown(engine, monkeypatch)


async def test_tenant_byok_routing_priority_revocation_and_paid_blocking(monkeypatch) -> None:
    """Verify tenant BYOK routing uses decrypted tenant credential, respects priority & revocation, and enforces zero-paid."""
    app, engine, factory, _settings = await _setup_app(monkeypatch)
    seen_credentials: list[str | None] = []

    class _CaptureAdapter(BaseExecutionAdapter):
        def __init__(self, target) -> None:
            self._target = target

        async def execute_chat(self, request: ProviderExecutionRequest) -> NormalizedCompletionResult:
            seen_credentials.append(self._target.credential)
            return NormalizedCompletionResult(
                provider=request.provider_slug,
                model=request.model_id,
                content=f"ok:{request.provider_slug}:{request.model_id}",
                finish_reason="stop",
                prompt_tokens=4,
                completion_tokens=4,
                total_tokens=8,
                usage_reported=True,
                actual_cost_usd=0.0,
                latency_ms=5.0,
            )

    test_gw = GatewayService(adapter_factory=lambda target, s: _CaptureAdapter(target))
    app.dependency_overrides[get_chat_service] = lambda: ChatCompletionService(test_gw)

    try:
        async with factory() as db:
            async with db.begin():
                p = ProviderRecord(
                    slug="ollama",
                    display_name="Global Ollama",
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
                    )
                )

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            reg_a = await client.post(
                "/saas/auth/register",
                json={
                    "email": "route-a@acme.io",
                    "full_name": "Route A",
                    "password": "PasswordRoute123!",
                    "organization_name": "Route Alpha",
                },
            )
            reg_b = await client.post(
                "/saas/auth/register",
                json={
                    "email": "route-b@beta.io",
                    "full_name": "Route B",
                    "password": "PasswordRoute123!",
                    "organization_name": "Route Beta",
                },
            )
            org_a = reg_a.json()["active_organization"]["id"]
            hdr_a = {"Authorization": f"Bearer {reg_a.json()['access_token']}"}
            org_b = reg_b.json()["active_organization"]["id"]
            hdr_b = {"Authorization": f"Bearer {reg_b.json()['access_token']}"}

            # Org B adds a custom BYOK provider with priority=10 & model allowlist
            byok_b = await client.post(
                f"/saas/orgs/{org_b}/providers",
                headers=hdr_b,
                json={
                    "provider_slug": "beta-groq",
                    "display_name": "Beta Groq Free",
                    "adapter_type": "openai_compatible",
                    "base_url": "https://api.groq.com/openai/v1",
                    "auth_required": True,
                    "credential": "gsk_beta_runtime_secret_9999",
                    "is_enabled": True,
                    "priority": 10,
                    "free_tier_eligible": True,
                    "requires_billing": False,
                    "allowed_models": ["free-byok-model"],
                },
            )
            assert byok_b.status_code == 200
            cfg_b_id = byok_b.json()["id"]

            # Execute completion under Org B -> uses decrypted Org B BYOK secret & records org_b
            key_b = (
                await client.post(
                    f"/saas/orgs/{org_b}/api-keys",
                    headers=hdr_b,
                    json={"name": "gw-b", "role": "gateway"},
                )
            ).json()["api_key"]
            comp_b = await client.post(
                "/v1/chat/completions",
                headers={"Authorization": f"Bearer {key_b}"},
                json={
                    "model": "free-byok-model",
                    "provider": "beta-groq",
                    "messages": [{"role": "user", "content": "hi"}],
                },
            )
            assert comp_b.status_code == 200
            assert seen_credentials == ["gsk_beta_runtime_secret_9999"]

            # Verify FK-safe ProviderAttempt (provider_id is None for custom BYOK) & tenant attribution
            async with factory() as db:
                req_row = (
                    await db.execute(
                        select(GatewayRequest).where(GatewayRequest.organization_id == org_b)
                    )
                ).scalar_one()
                assert req_row.selected_provider == "beta-groq"
                att_row = (
                    await db.execute(
                        select(ProviderAttempt).where(
                            ProviderAttempt.gateway_request_id == req_row.id
                        )
                    )
                ).scalar_one()
                assert att_row.provider_id is None

            # Org A CANNOT use Org B's private BYOK provider/model
            key_a = (
                await client.post(
                    f"/saas/orgs/{org_a}/api-keys",
                    headers=hdr_a,
                    json={"name": "gw-a", "role": "gateway"},
                )
            ).json()["api_key"]
            comp_a_denied = await client.post(
                "/v1/chat/completions",
                headers={"Authorization": f"Bearer {key_a}"},
                json={
                    "model": "free-byok-model",
                    "messages": [{"role": "user", "content": "hi"}],
                },
            )
            assert comp_a_denied.status_code == 503

            # Revoke Org B credential -> future execution blocked cleanly (503)
            await client.post(
                f"/saas/orgs/{org_b}/providers/{cfg_b_id}/revoke-credential",
                headers=hdr_b,
            )
            comp_b_after_revoke = await client.post(
                "/v1/chat/completions",
                headers={"Authorization": f"Bearer {key_b}"},
                json={
                    "model": "free-byok-model",
                    "provider": "beta-groq",
                    "messages": [{"role": "user", "content": "hi"}],
                },
            )
            assert comp_b_after_revoke.status_code == 503

            # Zero-paid policy blocks paid hosts even when customer brings own key
            paid_openai = await client.post(
                f"/saas/orgs/{org_a}/providers",
                headers=hdr_a,
                json={
                    "provider_slug": "openai-byok",
                    "display_name": "Paid OpenAI",
                    "adapter_type": "openai_compatible",
                    "base_url": "https://api.openai.com/v1",
                    "auth_required": True,
                    "credential": "sk-paid-blocked-0001",
                    "is_enabled": True,
                    "free_tier_eligible": True,
                    "requires_billing": False,
                },
            )
            assert paid_openai.status_code == 403
    finally:
        await _teardown(engine, monkeypatch)
