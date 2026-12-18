"""API v1 router registry.

Implemented v1 endpoints:
- POST /v1/chat/completions
- GET  /v1/requests
- GET  /v1/requests/{request_id}
- GET  /v1/requests/{request_id}/attempts
- GET  /v1/failovers
- GET  /v1/usage

Planned future v1 endpoints:
- GET  /v1/models
"""

from fastapi import APIRouter

from app.api.v1.chat import router as chat_router
from app.api.v1.observability import router as observability_router

v1_router = APIRouter(prefix="/v1")
v1_router.include_router(chat_router)
v1_router.include_router(observability_router)
