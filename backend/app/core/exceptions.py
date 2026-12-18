"""Centralized domain exceptions and FastAPI exception handlers."""

import logging
from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.logging import correlation_id_ctx, redact_sensitive_text, request_id_ctx

logger = logging.getLogger(__name__)


class GatewayException(Exception):
    """Base exception for controlled gateway error responses."""

    def __init__(
        self,
        message: str,
        status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR,
        error_code: str = "gateway_error",
        details: list[dict[str, str]] | None = None,
        upstream_status_code: int | None = None,
        retry_after_seconds: int | None = None,
        quota_context: dict[str, object] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.error_code = error_code
        self.details = details
        self.upstream_status_code = upstream_status_code
        self.retry_after_seconds = retry_after_seconds
        self.quota_context = quota_context


class UnsupportedFeatureError(GatewayException):
    """Raised when a valid request asks for an unimplemented feature (e.g., streaming)."""

    def __init__(self, message: str) -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_400_BAD_REQUEST,
            error_code="unsupported_feature",
        )


class AuthenticationError(GatewayException):
    """Raised when gateway API authentication fails or header is malformed."""

    def __init__(self, message: str = "Invalid or missing gateway credentials.") -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_401_UNAUTHORIZED,
            error_code="authentication_error",
        )


class AuthorizationError(GatewayException):
    """Raised when caller lacks administrative privileges for an operation."""

    def __init__(self, message: str = "Administrative authorization required.") -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_403_FORBIDDEN,
            error_code="forbidden",
        )


class BudgetRestrictionError(GatewayException):
    """Raised when a request or provider violates the zero-paid-budget policy."""

    def __init__(
        self,
        message: str = "Operation blocked by zero-paid-budget enforcement policy.",
    ) -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_403_FORBIDDEN,
            error_code="budget_restriction",
        )


class RateLimitExhaustedError(GatewayException):
    """Raised when gateway or upstream rate limits are exceeded."""

    def __init__(
        self,
        message: str = "Rate limit exhausted.",
        upstream_status_code: int | None = None,
        retry_after_seconds: int | None = None,
        quota_context: dict[str, object] | None = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            error_code="rate_limit_exhausted",
            upstream_status_code=upstream_status_code,
            retry_after_seconds=retry_after_seconds,
            quota_context=quota_context,
        )


class QuotaExhaustedError(GatewayException):
    """Raised when a free-tier provider or tenant plan quota is exhausted."""

    def __init__(
        self,
        message: str = "Free-tier provider quota exhausted.",
        upstream_status_code: int | None = None,
        retry_after_seconds: int | None = None,
        quota_context: dict[str, object] | None = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            error_code="quota_exhausted",
            upstream_status_code=upstream_status_code,
            retry_after_seconds=retry_after_seconds,
            quota_context=quota_context,
        )


class ProviderConfigurationError(GatewayException):
    """Raised when a provider configuration or adapter validation check fails."""

    def __init__(
        self,
        message: str = "Provider configuration is invalid.",
        upstream_status_code: int | None = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_502_BAD_GATEWAY,
            error_code="provider_configuration_error",
            upstream_status_code=upstream_status_code,
        )


class ProviderUnavailableError(GatewayException):
    """Raised when an upstream provider fails or is unreachable."""

    def __init__(
        self,
        message: str = "Upstream provider is currently unavailable.",
        upstream_status_code: int | None = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            error_code="provider_unavailable",
            upstream_status_code=upstream_status_code,
        )


class DependencyUnavailableError(GatewayException):
    """Raised when a required infrastructure dependency (e.g. Redis) is unavailable."""

    def __init__(self, message: str = "Required infrastructure dependency is unavailable.") -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            error_code="dependency_unavailable",
        )


class ProviderTimeoutError(GatewayException):
    """Raised when an upstream provider exceeds the configured execution timeout."""

    def __init__(self, message: str = "Upstream provider request timed out.") -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            error_code="provider_timeout",
        )


class RequestNotFoundError(GatewayException):
    """Raised when a requested gateway request ID does not exist in persistence."""

    def __init__(self, request_id: str) -> None:
        super().__init__(
            message=f"Gateway request '{request_id}' was not found.",
            status_code=status.HTTP_404_NOT_FOUND,
            error_code="request_not_found",
        )


class ModelUnavailableError(GatewayException):
    """Raised when a requested model is not available/pulled on the target provider."""

    def __init__(
        self,
        message: str = "Requested model is not available on the target provider.",
        upstream_status_code: int | None = 404,
    ) -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_404_NOT_FOUND,
            error_code="model_not_found",
            upstream_status_code=upstream_status_code,
        )


def _error_payload(
    error_code: str,
    message: str,
    details: list[dict[str, str]] | None = None,
    retry_after_seconds: int | None = None,
    quota_context: dict[str, object] | None = None,
) -> dict[str, object]:
    error_body: dict[str, object] = {
        "code": error_code,
        "message": redact_sensitive_text(message),
        "request_id": request_id_ctx.get(),
        "correlation_id": correlation_id_ctx.get(),
    }
    if retry_after_seconds is not None:
        error_body["retry_after_seconds"] = retry_after_seconds
    if quota_context:
        for key in ("limit_type", "current_usage", "limit", "remaining", "reset_at"):
            if key in quota_context and quota_context[key] is not None:
                error_body[key] = quota_context[key]
    if details:
        error_body["details"] = details
    return {"error": error_body}


def register_exception_handlers(app: FastAPI) -> None:
    """Attach centralized exception handlers to the FastAPI instance."""

    @app.exception_handler(GatewayException)
    async def handle_gateway_exception(_request: Request, exc: GatewayException) -> JSONResponse:
        headers: dict[str, str] = {}
        if exc.retry_after_seconds is not None:
            headers["Retry-After"] = str(max(1, exc.retry_after_seconds))
        return JSONResponse(
            status_code=exc.status_code,
            headers=headers,
            content=_error_payload(
                exc.error_code,
                exc.message,
                exc.details,
                retry_after_seconds=exc.retry_after_seconds,
                quota_context=exc.quota_context,
            ),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_exception(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        safe_details = [
            {
                "field": ".".join(str(part) for part in err.get("loc", ())),
                "reason": str(err.get("msg", "Invalid value")),
            }
            for err in exc.errors()
        ]
        logger.warning("Request validation error on %d field(s)", len(safe_details))
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content=_error_payload(
                "validation_error",
                "Request validation failed.",
                details=safe_details,
            ),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_exception(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled gateway exception: %s", type(exc).__name__)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=_error_payload("internal_error", "An unexpected internal error occurred."),
        )
