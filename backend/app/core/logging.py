"""Structured logging configuration with correlation IDs and sensitive-data redaction."""

from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
import re
import sys

request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")
correlation_id_ctx: ContextVar[str] = ContextVar("correlation_id", default="-")

_SENSITIVE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)(bearer\s+)(?!api\b|token\b)[a-z0-9._\-]{4,}"), r"\1[REDACTED]"),
    (re.compile(r"(?i)((?:x-api-key|x-goog-api-key|x-sandbox-signature|api[_-]?key)\s*[:=]\s*)[^\s,;\"']+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)((?:postgres_password|redis_password|gateway_api_key_pepper|saas_session_secret|byok_encryption_key|billing_webhook_secret|groq_api_key|gemini_api_key|huggingface_api_token|smtp_password|password|passwd|secret|access_token)\s*[:=]\s*[\"']?)[^\s,;\"']+"), r"\1[REDACTED]"),
    (re.compile(r"\b(?:sk|gsk|hf|ugw)_[A-Za-z0-9_\-]{8,}\b"), "[REDACTED_KEY]"),
    (re.compile(r"\b(?:uver|urst|uinv)_[A-Za-z0-9_\-]{8,}\b"), "[REDACTED_TOKEN]"),
    (re.compile(r"(?i)([?&](?:token|reset_token|verify_token|invite_token)=)[^&\s\"']+"), r"\1[REDACTED]"),
    (re.compile(r"\busess_[A-Za-z0-9_\-\.]{12,}\b"), "[REDACTED_SESSION]"),
    (re.compile(r"\bvault:v[12]:[^\s,;\"']+"), "[REDACTED_VAULT]"),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{12,}\b"), "[REDACTED_KEY]"),
    (re.compile(r"(?i)([a-z0-9+.\-]+://[^:/@\s]*:)[^@\s]+(@)"), r"\1[REDACTED]\2"),
)


def redact_sensitive_text(value: str) -> str:
    """Mask bearer tokens, provider API keys, and URL passwords in log text."""
    sanitized = value
    for pattern, replacement in _SENSITIVE_PATTERNS:
        sanitized = pattern.sub(replacement, sanitized)
    return sanitized


class StructuredJsonFormatter(logging.Formatter):
    """Formats log records as single-line structured JSON objects."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "request_id": request_id_ctx.get(),
            "correlation_id": correlation_id_ctx.get(),
            "message": redact_sensitive_text(record.getMessage()),
        }
        if record.exc_info:
            payload["exception"] = redact_sensitive_text(
                self.formatException(record.exc_info)
            )
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Configure root logging handler with structured JSON formatting."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(StructuredJsonFormatter())

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.addHandler(handler)
    root_logger.setLevel(numeric_level)

    for noisy_logger in ("uvicorn.access",):
        logging.getLogger(noisy_logger).setLevel(logging.WARNING)
