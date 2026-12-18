"""HTTP security middleware: request body size enforcement and security response headers."""

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.logging import correlation_id_ctx, request_id_ctx


class _PayloadTooLargeSignal(Exception):
    """Internal signal raised when streamed body exceeds configured byte cap."""


class RequestSizeLimitMiddleware:
    """ASGI middleware enforcing max request body bytes on direct backend traffic."""

    def __init__(self, app: ASGIApp, *, max_body_bytes: int) -> None:
        self.app = app
        self.max_body_bytes = max(1024, max_body_bytes)

    def _too_large_response(self) -> JSONResponse:
        return JSONResponse(
            status_code=413,
            content={
                "error": {
                    "code": "payload_too_large",
                    "message": (
                        f"Request payload exceeds maximum allowed size of {self.max_body_bytes} bytes."
                    ),
                    "request_id": request_id_ctx.get(),
                    "correlation_id": correlation_id_ctx.get(),
                }
            },
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers") or [])
        raw_cl = headers.get(b"content-length")
        if raw_cl is not None:
            try:
                content_length = int(raw_cl.decode("ascii"))
                if content_length > self.max_body_bytes:
                    resp = self._too_large_response()
                    await resp(scope, receive, send)
                    return
            except (UnicodeDecodeError, ValueError):
                pass

        received_bytes = 0
        response_started = False

        async def guarded_receive() -> Message:
            nonlocal received_bytes
            message = await receive()
            if message["type"] == "http.request":
                body_chunk = message.get("body", b"")
                received_bytes += len(body_chunk)
                if received_bytes > self.max_body_bytes:
                    raise _PayloadTooLargeSignal()
            return message

        async def tracked_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, guarded_receive, tracked_send)
        except _PayloadTooLargeSignal:
            if not response_started:
                resp = self._too_large_response()
                await resp(scope, receive, send)


class SecurityHeadersMiddleware:
    """Appends standard defensive HTTP security headers on every response."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                raw_headers: list[tuple[bytes, bytes]] = list(message.get("headers") or [])
                existing_keys = {k.lower() for k, _ in raw_headers}
                additions: list[tuple[bytes, bytes]] = [
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"strict-origin-when-cross-origin"),
                    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
                ]
                if path.startswith("/v1/") or path.startswith("/admin/") or path.startswith("/saas/"):
                    additions.append((b"cache-control", b"no-store"))
                for hdr_k, hdr_v in additions:
                    if hdr_k not in existing_keys:
                        raw_headers.append((hdr_k, hdr_v))
                message["headers"] = raw_headers
            await send(message)

        await self.app(scope, receive, send_with_headers)
