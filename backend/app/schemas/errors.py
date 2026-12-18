"""OpenAPI-documented structured error response schemas."""

from pydantic import BaseModel, Field


class ErrorDetailSchema(BaseModel):
    """Field-level validation detail without leaking raw input values."""

    field: str = Field(..., examples=["body.messages"])
    reason: str = Field(..., examples=["List should have at least 1 item after validation"])


class GatewayErrorBodySchema(BaseModel):
    """Consistent error envelope returned across all gateway failures."""

    code: str = Field(..., examples=["NO_ELIGIBLE_PROVIDER"])
    message: str = Field(..., examples=["No verified free or local provider is available."])
    request_id: str = Field(..., examples=["9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d"])
    correlation_id: str = Field(..., examples=["9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d"])
    details: list[ErrorDetailSchema] | None = None


class GatewayErrorResponseSchema(BaseModel):
    """Top-level error response wrapper."""

    error: GatewayErrorBodySchema
