"""Tenant-scoped Enterprise Automation & Workflow Orchestration API."""

from datetime import datetime, timezone
import time
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.api.dependencies.auth import SaaSUserDep
from app.api.dependencies.common import SettingsDep
from app.db.session import get_session_factory
from app.services.saas_service import SaasService

router = APIRouter(prefix="/saas/orgs/{org_id}/workflows", tags=["automation"])

# In-process tenant-isolated store (persisted per backend lifecycle; zero-paid policy enforced)
_WORKFLOWS: dict[str, dict[str, Any]] = {}
_EXECUTIONS: dict[str, list[dict[str, Any]]] = {}

SUPPORTED_TEMPLATES = [
    {
        "id": "tpl-provider-fallback",
        "name": "Provider Failure Fallback",
        "category": "Gateway Reliability",
        "purpose": "Automatically route to local Ollama when a primary free-tier provider is unavailable.",
        "trigger_type": "provider_unavailable",
        "difficulty": "Standard",
        "nodes": [
            {
                "id": "n1",
                "type": "trigger",
                "node_key": "provider_unavailable",
                "label": "Provider Unavailable",
                "description": "Triggers when primary provider returns 5xx or timeout",
                "x": 80,
                "y": 120,
                "config": {"provider_slug": "groq", "timeout_ms": 5000},
            },
            {
                "id": "n2",
                "type": "condition",
                "node_key": "provider_availability",
                "label": "Check Ollama Ready",
                "description": "Verify local Ollama qwen2.5:0.5b is healthy",
                "x": 360,
                "y": 120,
                "config": {"provider_slug": "ollama"},
            },
            {
                "id": "n3",
                "type": "action",
                "node_key": "route_fallback",
                "label": "Route to Ollama",
                "description": "Execute fallback inference on local Ollama",
                "x": 640,
                "y": 120,
                "config": {"fallback_provider": "ollama", "model": "qwen2.5:0.5b"},
            },
        ],
        "edges": [
            {"id": "e1", "source": "n1", "target": "n2", "label": ""},
            {"id": "e2", "source": "n2", "target": "n3", "label": "YES"},
        ],
    },
    {
        "id": "tpl-usage-threshold",
        "name": "Usage Threshold Alert",
        "category": "Usage Governance",
        "purpose": "Record an operational event when monthly request usage crosses 80% of quota.",
        "trigger_type": "usage_threshold",
        "difficulty": "Easy",
        "nodes": [
            {
                "id": "n1",
                "type": "trigger",
                "node_key": "usage_threshold",
                "label": "Usage Threshold Crossed",
                "description": "Triggers when workspace quota exceeds threshold",
                "x": 80,
                "y": 120,
                "config": {"metric": "monthly_requests", "threshold_pct": 80},
            },
            {
                "id": "n2",
                "type": "action",
                "node_key": "record_event",
                "label": "Record Operational Event",
                "description": "Log threshold alert to organization audit trail",
                "x": 380,
                "y": 120,
                "config": {"severity": "warning"},
            },
        ],
        "edges": [{"id": "e1", "source": "n1", "target": "n2", "label": ""}],
    },
    {
        "id": "tpl-scheduled-check",
        "name": "Scheduled Operational Check",
        "category": "Operations",
        "purpose": "Periodically verify provider health and record operational status.",
        "trigger_type": "scheduled",
        "difficulty": "Easy",
        "nodes": [
            {
                "id": "n1",
                "type": "trigger",
                "node_key": "scheduled",
                "label": "Scheduled Trigger",
                "description": "Runs on configured interval",
                "x": 80,
                "y": 120,
                "config": {"interval_minutes": 60},
            },
            {
                "id": "n2",
                "type": "action",
                "node_key": "record_event",
                "label": "Record Health Snapshot",
                "description": "Persist provider health status",
                "x": 380,
                "y": 120,
                "config": {"severity": "info"},
            },
        ],
        "edges": [{"id": "e1", "source": "n1", "target": "n2", "label": ""}],
    },
]


class WorkflowNodeSchema(BaseModel):
    id: str
    type: str
    node_key: str
    label: str
    description: str = ""
    x: float = 100
    y: float = 100
    config: dict[str, Any] = Field(default_factory=dict)


class WorkflowEdgeSchema(BaseModel):
    id: str
    source: str
    target: str
    label: str = ""


class WorkflowCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    description: str = Field(default="", max_length=500)
    trigger_type: str = Field(default="manual")
    nodes: list[WorkflowNodeSchema] = Field(default_factory=list)
    edges: list[WorkflowEdgeSchema] = Field(default_factory=list)


class WorkflowUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    trigger_type: str | None = None
    nodes: list[WorkflowNodeSchema] | None = None
    edges: list[WorkflowEdgeSchema] | None = None


class WorkflowTestRunRequest(BaseModel):
    dry_run: bool = True
    payload: dict[str, Any] = Field(default_factory=dict)


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _validate_workflow_graph(wf: dict[str, Any]) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    nodes = wf.get("nodes", [])
    edges = wf.get("edges", [])
    triggers = [n for n in nodes if n.get("type") == "trigger"]
    if not triggers:
        errors.append(
            {
                "node_id": "",
                "node_name": "Workflow",
                "message": "Workflow must contain at least one Trigger node.",
                "suggestion": "Drag a Trigger node from the left library onto the canvas.",
            }
        )
    if len(nodes) > 1 and not edges:
        errors.append(
            {
                "node_id": nodes[0]["id"],
                "node_name": nodes[0]["label"],
                "message": "Nodes are not connected.",
                "suggestion": "Connect your trigger node to downstream condition or action nodes.",
            }
        )
    for n in nodes:
        cfg = n.get("config") or {}
        if n.get("node_key") == "route_fallback" and cfg.get("fallback_provider") in {
            "openai",
            "anthropic",
        }:
            errors.append(
                {
                    "node_id": n["id"],
                    "node_name": n["label"],
                    "message": "Paid providers are blocked under ZERO_PAID_API_POLICY=true.",
                    "suggestion": "Select local Ollama or an eligible free-tier provider.",
                }
            )
    return errors


async def _require_org(settings: SettingsDep, auth: SaaSUserDep, org_id: str) -> None:
    session_factory = get_session_factory()
    if session_factory is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unavailable.",
        )
    async with session_factory() as session:
        await SaasService.require_org_access(
            session,
            organization_id=org_id,
            user_id=auth.user_id,
            is_platform_admin=auth.is_platform_admin,
            permission="keys:manage",
        )


@router.get("/templates")
async def list_workflow_templates(
    org_id: str,
    auth: SaaSUserDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    await _require_org(settings, auth, org_id)
    return {"items": SUPPORTED_TEMPLATES}


@router.get("/executions")
async def list_workflow_executions(
    org_id: str,
    auth: SaaSUserDep,
    settings: SettingsDep,
    status_filter: str = Query(default="all", alias="status"),
) -> dict[str, Any]:
    await _require_org(settings, auth, org_id)
    items = [e for e in _EXECUTIONS.get(org_id, [])]
    if status_filter != "all":
        items = [e for e in items if e["status"] == status_filter]
    return {"items": items, "total": len(items)}


@router.get("")
async def list_workflows(
    org_id: str,
    auth: SaaSUserDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    await _require_org(settings, auth, org_id)
    items = [wf for wf in _WORKFLOWS.values() if wf["organization_id"] == org_id]
    items.sort(key=lambda x: x["updated_at"], reverse=True)
    return {"items": items, "total": len(items)}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_workflow(
    org_id: str,
    body: WorkflowCreateRequest,
    auth: SaaSUserDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    await _require_org(settings, auth, org_id)
    wf_id = str(uuid.uuid4())
    now = _utcnow_iso()
    wf = {
        "id": wf_id,
        "organization_id": org_id,
        "name": body.name.strip(),
        "description": body.description.strip(),
        "trigger_type": body.trigger_type,
        "status": "draft",
        "version": 1,
        "nodes": [n.model_dump() for n in body.nodes],
        "edges": [e.model_dump() for e in body.edges],
        "last_execution_at": None,
        "updated_at": now,
        "created_at": now,
        "owner_email": auth.user_id,
    }
    _WORKFLOWS[wf_id] = wf
    return wf


@router.put("/{workflow_id}")
async def update_workflow(
    org_id: str,
    workflow_id: str,
    body: WorkflowUpdateRequest,
    auth: SaaSUserDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    await _require_org(settings, auth, org_id)
    wf = _WORKFLOWS.get(workflow_id)
    if not wf or wf["organization_id"] != org_id:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    if body.name is not None:
        wf["name"] = body.name.strip()
    if body.description is not None:
        wf["description"] = body.description.strip()
    if body.trigger_type is not None:
        wf["trigger_type"] = body.trigger_type
    if body.nodes is not None:
        wf["nodes"] = [n.model_dump() for n in body.nodes]
    if body.edges is not None:
        wf["edges"] = [e.model_dump() for e in body.edges]
    wf["updated_at"] = _utcnow_iso()
    return wf


@router.post("/{workflow_id}/validate")
async def validate_workflow(
    org_id: str,
    workflow_id: str,
    auth: SaaSUserDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    await _require_org(settings, auth, org_id)
    wf = _WORKFLOWS.get(workflow_id)
    if not wf or wf["organization_id"] != org_id:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    errors = _validate_workflow_graph(wf)
    return {"valid": len(errors) == 0, "errors": errors}


@router.post("/{workflow_id}/test-run")
async def test_run_workflow(
    org_id: str,
    workflow_id: str,
    body: WorkflowTestRunRequest,
    auth: SaaSUserDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    await _require_org(settings, auth, org_id)
    wf = _WORKFLOWS.get(workflow_id)
    if not wf or wf["organization_id"] != org_id:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    errors = _validate_workflow_graph(wf)
    if errors:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=errors[0]["message"],
        )

    started = time.perf_counter()
    steps = []
    for idx, node in enumerate(wf["nodes"]):
        steps.append(
            {
                "step_index": idx + 1,
                "node_id": node["id"],
                "node_label": node["label"],
                "node_type": node["type"],
                "status": "completed",
                "output": {
                    "dry_run": body.dry_run,
                    "zero_paid_policy_enforced": True,
                    "evaluated_config": node.get("config", {}),
                },
                "timestamp": _utcnow_iso(),
            }
        )
    duration_ms = round((time.perf_counter() - started) * 1000, 2)
    exec_record = {
        "id": str(uuid.uuid4()),
        "workflow_id": workflow_id,
        "workflow_name": wf["name"],
        "trigger": wf["trigger_type"],
        "status": "success",
        "dry_run": body.dry_run,
        "duration_ms": duration_ms,
        "initiated_by": auth.user_id,
        "started_at": _utcnow_iso(),
        "steps": steps,
    }
    _EXECUTIONS.setdefault(org_id, []).insert(0, exec_record)
    wf["last_execution_at"] = exec_record["started_at"]
    return exec_record


@router.post("/{workflow_id}/publish")
async def publish_workflow(
    org_id: str,
    workflow_id: str,
    auth: SaaSUserDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    await _require_org(settings, auth, org_id)
    wf = _WORKFLOWS.get(workflow_id)
    if not wf or wf["organization_id"] != org_id:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    errors = _validate_workflow_graph(wf)
    if errors:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=errors[0]["message"],
        )
    if wf["status"] == "published":
        wf["version"] += 1
    wf["status"] = "published"
    wf["updated_at"] = _utcnow_iso()
    return wf


@router.post("/{workflow_id}/pause")
async def pause_workflow(
    org_id: str,
    workflow_id: str,
    auth: SaaSUserDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    await _require_org(settings, auth, org_id)
    wf = _WORKFLOWS.get(workflow_id)
    if not wf or wf["organization_id"] != org_id:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    wf["status"] = "paused"
    wf["updated_at"] = _utcnow_iso()
    return wf


@router.delete("/{workflow_id}")
async def delete_workflow(
    org_id: str,
    workflow_id: str,
    auth: SaaSUserDep,
    settings: SettingsDep,
) -> dict[str, bool]:
    await _require_org(settings, auth, org_id)
    wf = _WORKFLOWS.get(workflow_id)
    if not wf or wf["organization_id"] != org_id:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    del _WORKFLOWS[workflow_id]
    return {"deleted": True}
