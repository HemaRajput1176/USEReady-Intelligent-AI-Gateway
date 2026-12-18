"""Pytest fixtures for gateway unit and API tests."""

from collections.abc import Generator
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app


@pytest.fixture()
def test_settings() -> Settings:
    """Provide isolated test settings without external database dependencies."""
    return Settings(
        _env_file=None,
        environment="test",
        phase="Phase 1 Foundation",
        check_dependencies_on_health=False,
        database_url=None,
        redis_url=None,
    )


@pytest.fixture()
def client(test_settings: Settings) -> Generator[TestClient, None, None]:
    """Provide FastAPI TestClient wired with isolated test settings."""
    app = create_app(test_settings)
    app.dependency_overrides[get_settings] = lambda: test_settings
    with TestClient(app) as test_client:
        yield test_client
