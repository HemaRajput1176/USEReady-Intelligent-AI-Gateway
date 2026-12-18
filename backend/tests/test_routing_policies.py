"""Tests for RoutingPolicy CRUD, zero-paid validation, latency metrics, and GatewayService ordering."""

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.core.security import hash_api_key
from app.db import session as db_session_module
from app.db.base import Base
from app.main import create_app
from app.models.registry import ModelRecord, ProviderRecord
from app.services.gateway_service import GatewayService


async def test_routing_policy_crud_zero_paid_enforcement_and_gateway_priority(
    monkeypatch,
) -> None:
    """Verify RoutingPolicy CRUD, RBAC, paid-provider rejection, and GatewayService ordering."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(db_session_module, "_engine", engine)
    monkeypatch.setattr(db_session_module, "_session_factory", factory)

    pepper = "routing-test-pepper-123"
    admin_tok = "routing_admin_token"
    gw_tok = "routing_gw_token"
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url="sqlite+aiosqlite:///:memory:",
        require_gateway_api_key=True,
        require_admin_api_key=True,
        admin_api_key_hashes=[hash_api_key(admin_tok, pepper=pepper)],
        gateway_api_key_hashes=[hash_api_key(gw_tok, pepper=pepper)],
        gateway_api_key_pepper=pepper,
    )
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    adm_hdr = {"Authorization": f"Bearer {admin_tok}"}
    gw_hdr = {"Authorization": f"Bearer {gw_tok}"}

    try:
        async with factory() as session:
            async with session.begin():
                p_ollama = ProviderRecord(
                    slug="ollama",
                    display_name="Ollama Local",
                    provider_type="local",
                    adapter_type="ollama",
                    protocol="ollama_rest",
                    base_url="http://localhost:11434",
                    auth_required=False,
                    free_tier_eligible=True,
                    requires_billing=False,
                    status="available",
                    is_enabled=True,
                    adapter_validated=True,
                )
                p_groq = ProviderRecord(
                    slug="groq",
                    display_name="Groq",
                    provider_type="hosted",
                    adapter_type="openai_compatible",
                    protocol="openai_chat",
                    base_url="https://api.groq.com/openai/v1",
                    auth_required=True,
                    credential_env_var="GROQ_API_KEY",
                    free_tier_eligible=True,
                    requires_billing=False,
                    status="available",
                    is_enabled=True,
                    adapter_validated=True,
                )
                p_paid = ProviderRecord(
                    slug="paid-cloud",
                    display_name="Paid Cloud",
                    provider_type="hosted",
                    adapter_type="openai_compatible",
                    protocol="openai_chat",
                    base_url="https://paid.example.com/v1",
                    auth_required=True,
                    free_tier_eligible=False,
                    requires_billing=True,
                    status="configured",
                    is_enabled=False,
                    adapter_validated=False,
                )
                session.add_all([p_ollama, p_groq, p_paid])
                await session.flush()
                session.add_all(
                    [
                        ModelRecord(
                            provider_id=p_ollama.id,
                            model_id="shared-model",
                            is_available=True,
                            verification_status="available",
                        ),
                        ModelRecord(
                            provider_id=p_groq.id,
                            model_id="shared-model",
                            is_available=True,
                            verification_status="available",
                        ),
                        ModelRecord(
                            provider_id=p_ollama.id,
                            model_id="qwen2.5:0.5b",
                            is_available=True,
                            verification_status="available",
                        ),
                    ]
                )

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            # Non-admin gateway key blocked from CRUD
            assert (await client.get("/admin/routing-policies", headers=gw_hdr)).status_code == 403
            assert (
                await client.post(
                    "/admin/routing-policies",
                    headers=gw_hdr,
                    json={
                        "name": "blocked-gw",
                        "model_pattern": "*",
                        "strategy": "priority",
                        "provider_priority": ["ollama"],
                        "fallback_models": [],
                    },
                )
            ).status_code == 403

            # Reject paid/blocked providers under zero-paid policy
            paid_resp = await client.post(
                "/admin/routing-policies",
                headers=adm_hdr,
                json={
                    "name": "bad-paid",
                    "model_pattern": "shared-model",
                    "strategy": "priority",
                    "provider_priority": ["paid-cloud"],
                    "fallback_models": ["qwen2.5:0.5b"],
                },
            )
            assert paid_resp.status_code == 403
            assert paid_resp.json()["error"]["code"] == "budget_restriction"

            hf_resp = await client.post(
                "/admin/routing-policies",
                headers=adm_hdr,
                json={
                    "name": "bad-hf",
                    "model_pattern": "shared-model",
                    "strategy": "priority",
                    "provider_priority": ["huggingface"],
                    "fallback_models": [],
                },
            )
            assert hf_resp.status_code == 403

            # Create valid policy preferring ollama over groq for shared-model
            create_resp = await client.post(
                "/admin/routing-policies",
                headers=adm_hdr,
                json={
                    "name": "prefer-local-first",
                    "model_pattern": "shared-model",
                    "strategy": "priority",
                    "provider_priority": ["ollama", "groq"],
                    "fallback_models": ["qwen2.5:0.5b"],
                    "is_active": True,
                },
            )
            assert create_resp.status_code == 201
            policy_id = create_resp.json()["id"]

            # Verify GatewayService resolves targets in saved priority order (ollama first)
            gw = GatewayService()
            ordered = await gw.resolve_targets("shared-model", settings)
            assert ordered[0].candidate.slug == "ollama"
            assert ordered[1].candidate.slug == "groq"

            # Update policy to prefer groq first
            upd_resp = await client.put(
                f"/admin/routing-policies/{policy_id}",
                headers=adm_hdr,
                json={
                    "name": "prefer-groq-first",
                    "model_pattern": "shared-model",
                    "strategy": "latency",
                    "provider_priority": ["groq", "ollama"],
                    "fallback_models": ["qwen2.5:0.5b"],
                    "is_active": True,
                },
            )
            assert upd_resp.status_code == 200
            ordered_after = await gw.resolve_targets("shared-model", settings)
            assert ordered_after[0].candidate.slug == "groq"
            assert ordered_after[1].candidate.slug == "ollama"

            # Delete policy cleanly
            del_resp = await client.delete(
                f"/admin/routing-policies/{policy_id}", headers=adm_hdr
            )
            assert del_resp.status_code == 200
            assert del_resp.json()["deleted"] is True
            assert (await client.get("/admin/routing-policies", headers=adm_hdr)).json()["items"] == []
    finally:
        await engine.dispose()
        monkeypatch.setattr(db_session_module, "_engine", None)
        monkeypatch.setattr(db_session_module, "_session_factory", None)
