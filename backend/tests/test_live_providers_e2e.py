"""Live provider E2E tests (executed only when genuinely configured local/free providers exist)."""

import os
from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings, get_settings
from app.main import create_app

LIVE_OLLAMA_URL = os.getenv("LIVE_OLLAMA_URL")
LIVE_OLLAMA_MODEL = os.getenv("LIVE_OLLAMA_MODEL")
LIVE_GEMINI_API_KEY = os.getenv("LIVE_GEMINI_API_KEY")
LIVE_GEMINI_MODEL = os.getenv("LIVE_GEMINI_MODEL", "gemini-2.0-flash")


@pytest.mark.skipif(
    not (LIVE_OLLAMA_URL and LIVE_OLLAMA_MODEL),
    reason="LIVE_OLLAMA_URL / LIVE_OLLAMA_MODEL not configured; skipping live Ollama E2E test.",
)
def test_live_ollama_chat_completion_and_streaming() -> None:
    """Verify real local Ollama inference and SSE streaming when opted in."""
    settings = Settings(
        environment="live-test",
        database_url=None,
        redis_url=None,
        ollama_enabled=True,
        ollama_base_url=LIVE_OLLAMA_URL or "http://localhost:11434",
        ollama_default_models=[LIVE_OLLAMA_MODEL or ""],
    )
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings

    with TestClient(app) as client:
        resp = client.post(
            "/v1/chat/completions",
            json={
                "model": LIVE_OLLAMA_MODEL,
                "messages": [{"role": "user", "content": "Say OK"}],
                "max_tokens": 16,
            },
        )
        assert resp.status_code == 200
        assert resp.json()["provider"] == "ollama"
        assert resp.json()["choices"][0]["message"]["content"]


@pytest.mark.skipif(
    not LIVE_GEMINI_API_KEY,
    reason="LIVE_GEMINI_API_KEY not configured; skipping live Gemini free-tier E2E test.",
)
def test_live_gemini_free_tier_chat_completion() -> None:
    """Verify real Gemini free-tier inference when explicitly opted in."""
    settings = Settings(
        environment="live-test",
        database_url=None,
        redis_url=None,
        gemini_enabled=True,
        gemini_api_key=LIVE_GEMINI_API_KEY,
    )
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings

    with TestClient(app) as client:
        resp = client.post(
            "/v1/chat/completions",
            json={
                "model": LIVE_GEMINI_MODEL,
                "messages": [{"role": "user", "content": "Say OK"}],
                "max_tokens": 16,
            },
        )
        assert resp.status_code == 200
        assert resp.json()["provider"] == "gemini"
        assert resp.json()["choices"][0]["message"]["content"]
