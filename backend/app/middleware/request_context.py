"""Request context middleware for request/correlation IDs and structured access logs."""

import logging
import re
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.core.logging import correlation_id_ctx, request_id_ctx
from app.core.security import CORRELATION_ID_HEADER, REQUEST_ID_HEADER

logger = logging.getLogger("gateway.access")
_SAFE_HEADER_ID_RE = re.compile(r"^[A-Za-z0-9._\-]{1,64}$")


def _sanitize_header_id(raw: str | None, fallback: str) -> str:
    if raw:
        candidate = raw.strip()
        if _SAFE_HEADER_ID_RE.match(candidate):
            return candidate
    return fallback


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Attaches request and correlation IDs to contextvars and response headers."""

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        generated_id = str(uuid.uuid4())
        request_id = _sanitize_header_id(
            request.headers.get(REQUEST_ID_HEADER), generated_id
        )
        correlation_id = _sanitize_header_id(
            request.headers.get(CORRELATION_ID_HEADER), request_id
        )

        req_token = request_id_ctx.set(request_id)
        corr_token = correlation_id_ctx.set(correlation_id)
        start = time.perf_counter()

        try:
            response = await call_next(request)
        finally:
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            request_id_ctx.reset(req_token)
            correlation_id_ctx.reset(corr_token)

        response.headers[REQUEST_ID_HEADER] = request_id
        response.headers[CORRELATION_ID_HEADER] = correlation_id
        logger.info(
            "%s %s -> %s (%.2fms)",
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
        )
        return response
