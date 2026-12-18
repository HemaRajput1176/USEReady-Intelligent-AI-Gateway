"""Tests for configuration loading, CORS parsing, and security helpers."""

from app.core.config import Settings
from app.core.security import hash_api_key, verify_api_key_digest


def test_cors_origins_parses_comma_separated_string() -> None:
    """Verify comma-separated CORS_ORIGINS env string parses cleanly."""
    settings = Settings(
        _env_file=None,
        cors_origins="http://localhost:5173, https://gateway.example.com"  # type: ignore[arg-type]
    )
    assert settings.cors_origins == [
        "http://localhost:5173",
        "https://gateway.example.com",
    ]


def test_api_key_hashing_and_verification() -> None:
    """Verify deterministic SHA-256 hashing and constant-time verification."""
    digest = hash_api_key("gw_test_key_sample", pepper="unit-pepper")
    assert verify_api_key_digest("gw_test_key_sample", digest, pepper="unit-pepper")
    assert not verify_api_key_digest("wrong_key", digest, pepper="unit-pepper")
