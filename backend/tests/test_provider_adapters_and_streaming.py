"""Unit and mocked integration tests for Ollama, Gemini, OpenAI-compatible adapters, and SSE streaming."""

from collections.abc import AsyncIterator
import json

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.api.v1.chat import get_chat_service
from app.core.config import Settings, get_settings
from app.core.exceptions import (
    BudgetRestrictionError,
    ModelUnavailableError,
    ProviderConfigurationError,
    ProviderUnavailableError,
)
from app.db import session as db_session_module
from app.db.base import Base
from app.main import create_app
from app.models.observability import GatewayRequest
from app.models.registry import ModelRecord, ProviderRecord
from app.providers.execution import (
    BaseExecutionAdapter,
    GeminiFreeExecutionAdapter,
    NormalizedCompletionResult,
    OllamaExecutionAdapter,
    OpenAICompatibleExecutionAdapter,
    ProviderExecutionRequest,
    ProviderExecutor,
    ProviderMessageInput,
    StreamChunk,
)
from app.services.chat_service import ChatCompletionService
from app.services.gateway_service import GatewayService


def _exec_req(model_id: str = "llama3.2:3b") -> ProviderExecutionRequest:
    return ProviderExecutionRequest(
        provider_slug="test",
        model_id=model_id,
        messages=(
            ProviderMessageInput(role="system", content="Be concise."),
            ProviderMessageInput(role="user", content="Hello"),
        ),
        temperature=0.3,
        max_tokens=64,
        timeout_seconds=5.0,
        request_id="req-adapter-1",
    )


async def test_ollama_adapter_execution_streaming_and_model_not_found(
    monkeypatch,
) -> None:
    """Unit test: Ollama /api/chat JSON, NDJSON streaming, missing usage, and 404 mapping."""
    orig_client = httpx.AsyncClient

    # 1. Standard non-streaming execution
    ok_transport = httpx.MockTransport(
        lambda _req: httpx.Response(
            200,
            headers={"x-request-id": "oll-req-1"},
            json={
                "model": "llama3.2:3b",
                "message": {"role": "assistant", "content": "Hello from Ollama"},
                "done_reason": "stop",
                "prompt_eval_count": 10,
                "eval_count": 5,
            },
        )
    )
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda *a, **kw: orig_client(*a, transport=ok_transport, **kw)
    )
    adapter = OllamaExecutionAdapter(base_url="http://localhost:11434")
    res = await ProviderExecutor.execute(adapter, _exec_req("llama3.2:3b"))
    assert res.content == "Hello from Ollama"
    assert res.usage_reported is True
    assert res.total_tokens == 15
    assert res.actual_cost_usd == 0.0
    assert res.provider_request_id == "oll-req-1"

    # 2. Missing usage stays None
    no_usage_transport = httpx.MockTransport(
        lambda _req: httpx.Response(
            200, json={"message": {"content": "No usage reported"}}
        )
    )
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **kw: orig_client(*a, transport=no_usage_transport, **kw),
    )
    res_no_usage = await ProviderExecutor.execute(adapter, _exec_req("llama3.2:3b"))
    assert res_no_usage.usage_reported is False
    assert res_no_usage.total_tokens is None

    # 3. 404 model not found -> ModelUnavailableError
    not_found_transport = httpx.MockTransport(lambda _req: httpx.Response(404))
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **kw: orig_client(*a, transport=not_found_transport, **kw),
    )
    with pytest.raises(ModelUnavailableError):
        await ProviderExecutor.execute(adapter, _exec_req("missing-model"))

    # 4. Real NDJSON incremental streaming
    ndjson_body = (
        json.dumps({"message": {"content": "Hel"}, "done": False})
        + "\n"
        + json.dumps({"message": {"content": "lo!"}, "done": False})
        + "\n"
        + json.dumps(
            {
                "message": {"content": ""},
                "done": True,
                "done_reason": "stop",
                "prompt_eval_count": 8,
                "eval_count": 3,
            }
        )
        + "\n"
    ).encode("utf-8")
    stream_transport = httpx.MockTransport(lambda _req: httpx.Response(200, content=ndjson_body))
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda *a, **kw: orig_client(*a, transport=stream_transport, **kw)
    )
    chunks = [c async for c in ProviderExecutor.stream(adapter, _exec_req("llama3.2:3b"))]
    assert "".join(c.content for c in chunks) == "Hello!"
    assert chunks[-1].finish_reason == "stop"
    assert chunks[-1].total_tokens == 11


async def test_gemini_free_adapter_execution_streaming_and_guardrails(
    monkeypatch,
) -> None:
    """Unit test: Gemini :generateContent, SSE :streamGenerateContent, header auth, and allowlist."""
    orig_client = httpx.AsyncClient
    adapter = GeminiFreeExecutionAdapter(
        base_url="https://generativelanguage.googleapis.com/v1beta",
        api_key="test-gemini-key",
        allowed_free_models=("gemini-2.0-flash",),
    )

    # Paid-only model blocked by free allowlist
    with pytest.raises(BudgetRestrictionError):
        await adapter.execute_chat(_exec_req("gemini-pro-paid-only"))

    # Non-HTTPS endpoint blocked
    insecure = GeminiFreeExecutionAdapter(
        base_url="http://untrusted.example.com/v1beta",
        api_key="test-gemini-key",
    )
    with pytest.raises(ProviderConfigurationError):
        await insecure.execute_chat(_exec_req("gemini-2.0-flash"))

    # Non-streaming execution verifies x-goog-api-key header (never in URL)
    def ok_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("x-goog-api-key") == "test-gemini-key"
        assert "test-gemini-key" not in str(request.url)
        return httpx.Response(
            200,
            json={
                "responseId": "gem-resp-99",
                "candidates": [
                    {
                        "content": {"parts": [{"text": "Gemini free reply"}]},
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 7,
                    "candidatesTokenCount": 4,
                    "totalTokenCount": 11,
                },
            },
        )

    t_ok = httpx.MockTransport(ok_handler)
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **kw: orig_client(*a, transport=t_ok, **kw))
    res = await ProviderExecutor.execute(adapter, _exec_req("gemini-2.0-flash"))
    assert res.content == "Gemini free reply"
    assert res.provider_request_id == "gem-resp-99"
    assert res.total_tokens == 11
    assert res.actual_cost_usd == 0.0

    # SSE streaming
    sse_bytes = (
        "data: "
        + json.dumps(
            {"candidates": [{"content": {"parts": [{"text": "Gem "}]}}]}
        )
        + "\n\n"
        + "data: "
        + json.dumps(
            {
                "responseId": "gem-stream-1",
                "candidates": [
                    {
                        "content": {"parts": [{"text": "stream"}]},
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 5,
                    "candidatesTokenCount": 2,
                    "totalTokenCount": 7,
                },
            }
        )
        + "\n\n"
    ).encode("utf-8")
    t_sse = httpx.MockTransport(lambda _r: httpx.Response(200, content=sse_bytes))
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **kw: orig_client(*a, transport=t_sse, **kw))
    chunks = [c async for c in ProviderExecutor.stream(adapter, _exec_req("gemini-2.0-flash"))]
    assert "".join(c.content for c in chunks) == "Gem stream"
    assert chunks[-1].total_tokens == 7
    assert chunks[-1].provider_request_id == "gem-stream-1"


async def test_openai_compatible_adapter_streaming(monkeypatch) -> None:
    """Unit test: OpenAI-compatible SSE streaming parsing."""
    orig_client = httpx.AsyncClient
    sse_bytes = (
        "data: "
        + json.dumps({"id": "chatcmpl-1", "choices": [{"delta": {"content": "Hi "}}]})
        + "\n\n"
        + "data: "
        + json.dumps(
            {
                "id": "chatcmpl-1",
                "choices": [{"delta": {"content": "there"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6},
            }
        )
        + "\n\n"
        + "data: [DONE]\n\n"
    ).encode("utf-8")

    transport = httpx.MockTransport(lambda _r: httpx.Response(200, content=sse_bytes))
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **kw: orig_client(*a, transport=transport, **kw))

    adapter = OpenAICompatibleExecutionAdapter(
        provider_slug="groq",
        base_url="https://api.groq.com/openai/v1",
        api_key="gsk_test",
    )
    chunks = [c async for c in ProviderExecutor.stream(adapter, _exec_req("llama-3.1-8b-instant"))]
    assert "".join(c.content for c in chunks) == "Hi there"
    assert chunks[-1].total_tokens == 6
    assert chunks[-1].provider_request_id == "chatcmpl-1"


async def test_e2e_streaming_failover_and_persistence(monkeypatch) -> None:
    """Mocked integration test: SSE streaming fails over from unavailable primary to secondary & persists."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with factory() as session:
        async with session.begin():
            p1 = ProviderRecord(
                slug="alpha-stream",
                display_name="Alpha Stream",
                provider_type="hosted",
                adapter_type="openai_compatible",
                protocol="openai_chat",
                base_url="https://alpha.local/v1",
                auth_required=False,
                free_tier_eligible=True,
                requires_billing=False,
                status="available",
                is_enabled=True,
                adapter_validated=True,
            )
            p2 = ProviderRecord(
                slug="ollama",
                display_name="Ollama",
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
            session.add_all([p1, p2])
            await session.flush()
            session.add_all(
                [
                    ModelRecord(provider_id=p1.id, model_id="llama3.2:3b", is_available=True),
                    ModelRecord(provider_id=p2.id, model_id="llama3.2:3b", is_available=True),
                ]
            )

    class _FailingStreamAdapter(BaseExecutionAdapter):
        def __init__(self) -> None:
            self.provider_slug = "alpha-stream"

        async def execute_chat(self, request: ProviderExecutionRequest) -> NormalizedCompletionResult:
            raise ProviderUnavailableError("down")

        async def stream_chat(self, request: ProviderExecutionRequest) -> AsyncIterator[StreamChunk]:
            raise ProviderUnavailableError("primary stream down")
            if False:  # pragma: no cover
                yield StreamChunk(content="")

    class _OkStreamAdapter(BaseExecutionAdapter):
        def __init__(self) -> None:
            self.provider_slug = "ollama"

        async def execute_chat(self, request: ProviderExecutionRequest) -> NormalizedCompletionResult:
            raise AssertionError("Should stream")

        async def stream_chat(self, request: ProviderExecutionRequest) -> AsyncIterator[StreamChunk]:
            yield StreamChunk(content="Chunk1 ", provider_request_id="oll-s1", actual_cost_usd=0.0)
            yield StreamChunk(
                content="Chunk2",
                finish_reason="stop",
                prompt_tokens=6,
                completion_tokens=4,
                total_tokens=10,
                usage_reported=True,
                provider_request_id="oll-s1",
                actual_cost_usd=0.0,
            )

    settings = Settings(_env_file=None, environment="test", database_url="sqlite+aiosqlite:///:memory:")
    gateway = GatewayService(
        adapter_factory=lambda t, _s: (
            _FailingStreamAdapter()
            if t.candidate.slug == "alpha-stream"
            else _OkStreamAdapter()
        )
    )
    chat_svc = ChatCompletionService(gateway_service=gateway)

    monkeypatch.setattr("app.main.init_db_engine", lambda _s: engine)
    monkeypatch.setattr("app.main.dispose_db_engine", lambda: _noop_async())
    monkeypatch.setattr(db_session_module, "_engine", engine)
    monkeypatch.setattr(db_session_module, "_session_factory", factory)

    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_chat_service] = lambda: chat_svc

    with TestClient(app) as client:
        with client.stream(
            "POST",
            "/v1/chat/completions",
            headers={"X-Request-ID": "req-sse-1", "X-Correlation-ID": "corr-sse-1"},
            json={
                "model": "llama3.2:3b",
                "messages": [{"role": "user", "content": "Stream test"}],
                "stream": True,
            },
        ) as resp:
            assert resp.status_code == 200
            assert resp.headers["content-type"].startswith("text/event-stream")
            assert resp.headers["X-Request-ID"] == "req-sse-1"
            body_text = "".join(resp.iter_text())
            assert "Chunk1 " in body_text
            assert "Chunk2" in body_text
            assert "data: [DONE]" in body_text

    async with factory() as verify_session:
        req = (
            await verify_session.execute(
                select(GatewayRequest).where(GatewayRequest.request_id == "req-sse-1")
            )
        ).scalar_one()
        assert req.is_streaming is True
        assert req.status == "succeeded"
        assert req.selected_provider == "ollama"
        assert req.provider_request_id == "oll-s1"
        assert req.fallback_triggered is True
        assert req.fallback_from_provider == "alpha-stream"
        assert req.total_tokens == 10

    await engine.dispose()


async def test_env_configured_ollama_execution_without_database(monkeypatch) -> None:
    """Mocked integration test: OLLAMA_ENABLED=true works without PostgreSQL using real Ollama adapter."""
    orig_client = httpx.AsyncClient
    transport = httpx.MockTransport(
        lambda _r: httpx.Response(
            200,
            json={
                "message": {"content": "Env Ollama ok"},
                "done_reason": "stop",
                "prompt_eval_count": 4,
                "eval_count": 3,
            },
        )
    )
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **kw: orig_client(*a, transport=transport, **kw))

    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=None,
        ollama_enabled=True,
        ollama_base_url="http://localhost:11434",
        ollama_default_models=["llama3.2:3b"],
    )
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings

    with TestClient(app) as client:
        resp = client.post(
            "/v1/chat/completions",
            json={
                "model": "llama3.2:3b",
                "messages": [{"role": "user", "content": "Hi"}],
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["provider"] == "ollama"
        assert data["choices"][0]["message"]["content"] == "Env Ollama ok"
        assert data["usage"]["estimated_cost_usd"] == 0.0


async def _noop_async() -> None:
    return None
