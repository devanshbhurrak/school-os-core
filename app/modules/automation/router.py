"""Automation routes — school-scoped and permission-checked."""
from __future__ import annotations

from fastapi import APIRouter, Depends, status

from app.core.authz import require
from app.core.context import RequestContext
from app.core.pagination import CursorPage, CursorParams
from app.db.session import SessionDep
from app.modules.automation import service
from app.modules.automation.permissions import (
    P_AUTOMATION_ACTIVATE,
    P_AUTOMATION_ARCHIVE,
    P_AUTOMATION_CREATE,
    P_AUTOMATION_LIST,
    P_AUTOMATION_PAUSE,
    P_AUTOMATION_READ,
    P_AUTOMATION_RUN_LIST,
    P_AUTOMATION_UPDATE,
)
from app.modules.automation.schemas import (
    AutomationCreate,
    AutomationLifecycleRequest,
    AutomationRead,
    AutomationRunRead,
    AutomationUpdate,
)

router = APIRouter(prefix="/automations", tags=["automation"])


@router.get("", response_model=CursorPage[AutomationRead])
async def list_automations(
    params: CursorParams = Depends(),
    status: str | None = None,
    automation_type: str | None = None,
    ctx: RequestContext = Depends(require(P_AUTOMATION_LIST)),
    session: SessionDep = None,
) -> CursorPage[AutomationRead]:
    page = await service.list_automations(
        session,
        ctx,
        params,
        status=status,
        automation_type=automation_type,
    )
    page.items = [AutomationRead.model_validate(item) for item in page.items]
    return page


@router.post("", response_model=AutomationRead, status_code=status.HTTP_201_CREATED)
async def create_automation(
    payload: AutomationCreate,
    ctx: RequestContext = Depends(require(P_AUTOMATION_CREATE)),
    session: SessionDep = None,
) -> AutomationRead:
    automation = await service.create_automation(session, ctx, payload)
    return AutomationRead.model_validate(automation)


@router.get("/{automation_id}", response_model=AutomationRead)
async def get_automation(
    automation_id: str,
    ctx: RequestContext = Depends(require(P_AUTOMATION_READ)),
    session: SessionDep = None,
) -> AutomationRead:
    automation = await service.get_automation(session, ctx, automation_id)
    return AutomationRead.model_validate(automation)


@router.patch("/{automation_id}", response_model=AutomationRead)
async def update_automation(
    automation_id: str,
    payload: AutomationUpdate,
    ctx: RequestContext = Depends(require(P_AUTOMATION_UPDATE)),
    session: SessionDep = None,
) -> AutomationRead:
    automation = await service.update_automation(session, ctx, automation_id, payload)
    return AutomationRead.model_validate(automation)


@router.post("/{automation_id}/activate", response_model=AutomationRead)
async def activate_automation(
    automation_id: str,
    payload: AutomationLifecycleRequest,
    ctx: RequestContext = Depends(require(P_AUTOMATION_ACTIVATE)),
    session: SessionDep = None,
) -> AutomationRead:
    automation = await service.activate_automation(
        session, ctx, automation_id, payload.version
    )
    return AutomationRead.model_validate(automation)


@router.post("/{automation_id}/pause", response_model=AutomationRead)
async def pause_automation(
    automation_id: str,
    payload: AutomationLifecycleRequest,
    ctx: RequestContext = Depends(require(P_AUTOMATION_PAUSE)),
    session: SessionDep = None,
) -> AutomationRead:
    automation = await service.pause_automation(
        session, ctx, automation_id, payload.version
    )
    return AutomationRead.model_validate(automation)


@router.post("/{automation_id}/archive", response_model=AutomationRead)
async def archive_automation(
    automation_id: str,
    payload: AutomationLifecycleRequest,
    ctx: RequestContext = Depends(require(P_AUTOMATION_ARCHIVE)),
    session: SessionDep = None,
) -> AutomationRead:
    automation = await service.archive_automation(
        session, ctx, automation_id, payload.version
    )
    return AutomationRead.model_validate(automation)


@router.get("/{automation_id}/runs", response_model=CursorPage[AutomationRunRead])
async def list_automation_runs(
    automation_id: str,
    params: CursorParams = Depends(),
    ctx: RequestContext = Depends(require(P_AUTOMATION_RUN_LIST)),
    session: SessionDep = None,
) -> CursorPage[AutomationRunRead]:
    page = await service.list_runs(session, ctx, automation_id, params)
    page.items = [AutomationRunRead.model_validate(item) for item in page.items]
    return page
