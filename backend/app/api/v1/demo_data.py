"""Platform Admin API endpoints for Persistent Demo Mode & 100-Student Demo Dataset."""

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, select

from app.api.dependencies.auth import AdminAuthContextDep, PlatformAdminDep
from app.db.session import get_session_factory
from app.models.observability import GatewayRequest
from app.models.saas import OrganizationMemberRecord, OrganizationRecord
from app.services.demo_data_service import DemoDataService

router = APIRouter(prefix="/admin/demo-data", tags=["Demo Data"])


class DemoToggleRequest(BaseModel):
    enabled: bool


class DemoResetRequest(BaseModel):
    batch_id: str
    confirm: bool = False


@router.get("/status")
async def get_demo_status(_admin: AdminAuthContextDep) -> dict:
    session_factory = get_session_factory()
    if session_factory is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="PostgreSQL session factory unavailable.",
        )
    async with session_factory() as session:
        return await DemoDataService.get_status(session)


@router.post("/toggle")
async def toggle_demo_mode(
    payload: DemoToggleRequest,
    admin: AdminAuthContextDep,
) -> dict:
    session_factory = get_session_factory()
    if session_factory is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="PostgreSQL session factory unavailable.",
        )
    async with session_factory() as session:
        async with session.begin():
            return await DemoDataService.set_demo_mode(
                session, payload.enabled, admin.subject
            )


@router.post("/generate")
async def generate_demo_data(admin: AdminAuthContextDep) -> dict:
    session_factory = get_session_factory()
    if session_factory is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="PostgreSQL session factory unavailable.",
        )
    async with session_factory() as session:
        async with session.begin():
            return await DemoDataService.generate_demo_dataset(session, admin.subject)


@router.get("/students")
async def list_demo_students(
    _admin: AdminAuthContextDep,
    search: str | None = Query(default=None),
    organization: str | None = Query(default=None),
    account_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict:
    session_factory = get_session_factory()
    if session_factory is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="PostgreSQL session factory unavailable.",
        )
    async with session_factory() as session:
        return await DemoDataService.list_demo_students(
            session,
            search=search,
            organization=organization,
            status=account_status,
            limit=limit,
            offset=offset,
        )


@router.post("/reset")
async def reset_demo_data(
    payload: DemoResetRequest,
    admin: AdminAuthContextDep,
) -> dict:
    if not payload.confirm:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Explicit confirmation (confirm=true) is required to reset demo data.",
        )
    session_factory = get_session_factory()
    if session_factory is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="PostgreSQL session factory unavailable.",
        )
    async with session_factory() as session:
        async with session.begin():
            return await DemoDataService.reset_demo_batch(
                session, payload.batch_id, admin.subject
            )


@router.get("/platform-orgs")
async def list_platform_organizations(_admin: PlatformAdminDep) -> dict:
    """List all organizations for authorized platform-admin inspection."""
    session_factory = get_session_factory()
    if session_factory is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="PostgreSQL session factory unavailable.",
        )
    async with session_factory() as session:
        orgs = (
            await session.execute(
                select(OrganizationRecord).order_by(OrganizationRecord.name.asc())
            )
        ).scalars().all()
        mem_counts = dict(
            (
                await session.execute(
                    select(
                        OrganizationMemberRecord.organization_id,
                        func.count(),
                    ).group_by(OrganizationMemberRecord.organization_id)
                )
            ).all()
        )
        req_counts = dict(
            (
                await session.execute(
                    select(
                        GatewayRequest.organization_id,
                        func.count(),
                    )
                    .where(GatewayRequest.organization_id.is_not(None))
                    .group_by(GatewayRequest.organization_id)
                )
            ).all()
        )
        return {
            "items": [
                {
                    "id": o.id,
                    "name": o.name,
                    "slug": o.slug,
                    "status": o.status,
                    "member_count": int(mem_counts.get(o.id, 0)),
                    "request_count": int(req_counts.get(o.id, 0)),
                }
                for o in orgs
            ]
        }
