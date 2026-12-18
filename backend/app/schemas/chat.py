"""Pydantic v2 request and response schemas for POST /v1/chat/completions."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

_MODEL_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:/\-]+$")


class ChatMessageSchema(BaseModel):
    """Single message turn in a chat completion request."""

    model_config = ConfigDict(extra="forbid")

    role: Literal["system", "user", "assistant", "tool"] = Field(
        ...,
        description="Message role (`system`, `user`, `assistant`, or `tool`).",
        examples=["user"],
    )
    content: str = Field(
        ...,
        min_length=1,
        max_length=100_000,
        description="Non-empty message text content.",
        examples=["Summarize the gateway routing lifecycle in one sentence."],
    )

    @field_validator("content")
    @classmethod
    def validate_non_blank_content(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Message content must not be empty or whitespace-only.")
        return value


class ChatCompletionRequestSchema(BaseModel):
    """OpenAI-compatible subset request body for unified chat completions."""

    model_config = ConfigDict(extra="forbid")

    model: str = Field(
        ...,
        min_length=1,
        max_length=160,
        description="Logical or provider-qualified model identifier.",
        examples=["llama3.2:3b"],
    )
    messages: list[ChatMessageSchema] = Field(
        ...,
        min_length=1,
        max_length=256,
        description="Ordered conversation messages (at least one required).",
    )
    temperature: float = Field(
        default=0.7,
        ge=0.0,
        le=2.0,
        description="Sampling temperature between 0.0 and 2.0.",
        examples=[0.7],
    )
    max_tokens: int | None = Field(
        default=None,
        ge=1,
        le=32768,
        description="Maximum completion tokens to generate (1 to 32768).",
        examples=[512],
    )
    stream: bool = Field(
        default=False,
        description="Enable Server-Sent Events (SSE) incremental streaming when supported by the selected provider.",
    )
    provider: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
        pattern=r"^[a-z0-9_-]+$",
        description="Optional explicit provider slug (e.g. 'groq', 'ollama'). Disables cross-provider fallback when specified.",
        examples=["groq"],
    )

    @field_validator("model")
    @classmethod
    def validate_model_identifier(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped or not _MODEL_ID_PATTERN.match(stripped):
            raise ValueError(
                "Model identifier must be non-empty and contain only alphanumeric, '.', '_', ':', '/', or '-' characters."
            )
        return stripped


class ChatCompletionChoiceMessageSchema(BaseModel):
    """Assistant message returned in a completion choice."""

    role: Literal["assistant"] = "assistant"
    content: str


class ChatCompletionChoiceSchema(BaseModel):
    """Single completion choice."""

    index: int = 0
    message: ChatCompletionChoiceMessageSchema
    finish_reason: str = "stop"


class ChatCompletionUsageSchema(BaseModel):
    """Token consumption and cost accounting (NULL when provider omits usage)."""

    usage_reported: bool = False
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    estimated_cost_usd: float | None = None


class ChatCompletionResponseSchema(BaseModel):
    """Normalized chat completion response returned by the LLM Gateway."""

    id: str
    object: Literal["chat.completion"] = "chat.completion"
    created: int
    model: str
    provider: str
    provider_request_id: str | None = None
    choices: list[ChatCompletionChoiceSchema]
    usage: ChatCompletionUsageSchema
    request_id: str
    correlation_id: str
