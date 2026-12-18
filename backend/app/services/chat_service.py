"""Chat completion service handling non-streaming and SSE streaming responses."""

from collections.abc import AsyncIterator
import time

from app.api.dependencies.auth import AuthContext
from app.core.config import Settings
from app.core.logging import correlation_id_ctx, request_id_ctx
from app.providers.execution import ProviderMessageInput
from app.schemas.chat import (
    ChatCompletionChoiceMessageSchema,
    ChatCompletionChoiceSchema,
    ChatCompletionRequestSchema,
    ChatCompletionResponseSchema,
    ChatCompletionUsageSchema,
)
from app.services.gateway_service import GatewayService


class ChatCompletionService:
    """Coordinates chat completion execution, streaming, and response formatting."""

    def __init__(self, gateway_service: GatewayService | None = None) -> None:
        self._gateway = gateway_service or GatewayService()

    async def create_completion(
        self,
        *,
        payload: ChatCompletionRequestSchema,
        settings: Settings,
        auth_context: AuthContext,
    ) -> ChatCompletionResponseSchema | AsyncIterator[str]:
        messages = tuple(
            ProviderMessageInput(role=msg.role, content=msg.content)
            for msg in payload.messages
        )

        if payload.stream:
            return await self._gateway.start_chat_stream(
                model=payload.model,
                messages=messages,
                temperature=payload.temperature,
                max_tokens=payload.max_tokens,
                settings=settings,
                subject=auth_context.subject,
                api_key_id=auth_context.api_key_id,
                organization_id=auth_context.organization_id,
                user_id=auth_context.user_id,
                key_rpm_limit=auth_context.rpm_limit,
                key_tpm_limit=auth_context.tpm_limit,
                explicit_provider=payload.provider,
            )

        result = await self._gateway.execute_chat_completion(
            model=payload.model,
            messages=messages,
            temperature=payload.temperature,
            max_tokens=payload.max_tokens,
            settings=settings,
            subject=auth_context.subject,
            api_key_id=auth_context.api_key_id,
            organization_id=auth_context.organization_id,
            user_id=auth_context.user_id,
            key_rpm_limit=auth_context.rpm_limit,
            key_tpm_limit=auth_context.tpm_limit,
            is_streaming=False,
            explicit_provider=payload.provider,
        )

        req_id = request_id_ctx.get()
        corr_id = correlation_id_ctx.get()
        return ChatCompletionResponseSchema(
            id=f"chatcmpl_{req_id}",
            created=int(time.time()),
            model=result.model,
            provider=result.provider,
            provider_request_id=result.provider_request_id,
            choices=[
                ChatCompletionChoiceSchema(
                    index=0,
                    message=ChatCompletionChoiceMessageSchema(content=result.content),
                    finish_reason=result.finish_reason,
                )
            ],
            usage=ChatCompletionUsageSchema(
                usage_reported=result.usage_reported,
                prompt_tokens=result.prompt_tokens,
                completion_tokens=result.completion_tokens,
                total_tokens=result.total_tokens,
                estimated_cost_usd=result.actual_cost_usd,
            ),
            request_id=req_id,
            correlation_id=corr_id,
        )
