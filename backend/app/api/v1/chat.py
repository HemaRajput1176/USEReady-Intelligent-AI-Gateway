"""Unified chat completions API route supporting JSON and SSE streaming."""

from fastapi import APIRouter, Depends, status
from fastapi.responses import StreamingResponse

from app.api.dependencies.auth import AuthContextDep
from app.api.dependencies.common import SettingsDep
from app.schemas.chat import ChatCompletionRequestSchema, ChatCompletionResponseSchema
from app.schemas.errors import GatewayErrorResponseSchema
from app.services.chat_service import ChatCompletionService

router = APIRouter(tags=["Chat Completions"])


def get_chat_service() -> ChatCompletionService:
    """Dependency provider enabling clean testing and service injection."""
    return ChatCompletionService()


@router.post(
    "/chat/completions",
    response_model=ChatCompletionResponseSchema,
    status_code=status.HTTP_200_OK,
    summary="Create unified chat completion",
    description=(
        "Unified OpenAI-compatible subset chat completions endpoint enforcing the "
        "Zero-Paid-API Policy (`max_monthly_spend_usd=0.0`, `allow_paid_providers=false`).\n\n"
        "**Streaming**: Set `stream=true` for Server-Sent Events (`text/event-stream`) from "
        "eligible streaming adapters (Ollama, Gemini Free Tier, OpenAI-compatible free tier).\n\n"
        "**Authentication**: Supply `Authorization: Bearer <gateway-key>` when "
        "`REQUIRE_GATEWAY_API_KEY=true`. Malformed Authorization headers are rejected with `401`."
    ),
    responses={
        400: {
            "model": GatewayErrorResponseSchema,
            "description": "Unsupported feature requested (e.g., provider does not support streaming or role).",
        },
        401: {
            "model": GatewayErrorResponseSchema,
            "description": "Missing or invalid gateway authentication credentials.",
        },
        403: {
            "model": GatewayErrorResponseSchema,
            "description": "Blocked by zero-paid-budget enforcement policy (`budget_restriction`).",
        },
        404: {
            "model": GatewayErrorResponseSchema,
            "description": "Requested model was not found on the target provider (`model_not_found`).",
        },
        422: {
            "model": GatewayErrorResponseSchema,
            "description": "Request validation failed (`validation_error`).",
        },
        429: {
            "model": GatewayErrorResponseSchema,
            "description": "Rate limit or free-tier quota exhausted (`rate_limit_exhausted` / `quota_exhausted`).",
        },
        502: {
            "model": GatewayErrorResponseSchema,
            "description": "Provider configuration or adapter validation error (`provider_configuration_error`).",
        },
        503: {
            "model": GatewayErrorResponseSchema,
            "description": "No verified eligible free/local provider configured (`NO_ELIGIBLE_PROVIDER`) or upstream unavailable (`provider_unavailable`).",
        },
        504: {
            "model": GatewayErrorResponseSchema,
            "description": "Upstream provider timed out (`provider_timeout`).",
        },
        500: {
            "model": GatewayErrorResponseSchema,
            "description": "Unexpected internal gateway error (`internal_error`).",
        },
    },
)
async def create_chat_completion(
    payload: ChatCompletionRequestSchema,
    settings: SettingsDep,
    auth_context: AuthContextDep,
    chat_service: ChatCompletionService = Depends(get_chat_service),
) -> ChatCompletionResponseSchema | StreamingResponse:
    """Validate, check limits/circuits, and route a completion or SSE stream."""
    result = await chat_service.create_completion(
        payload=payload,
        settings=settings,
        auth_context=auth_context,
    )
    if payload.stream:
        return StreamingResponse(
            result,  # type: ignore[arg-type]
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )
    return result  # type: ignore[return-value]
