"""Leave type, policy, application and balance routes."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query, status

from app.core.authz import require
from app.core.context import RequestContext
from app.core.pagination import CursorPage, CursorParams
from app.db.session import SessionDep
from app.modules.hr.employees.schemas import EmployeeArchive
from app.modules.hr.enums import LeaveApplicationStatus
from app.modules.hr.leave import service
from app.modules.hr.leave.schemas import (
    LeaveApplicationCreate,
    LeaveApplicationDecision,
    LeaveApplicationRead,
    LeaveApplicationUpdate,
    LeaveBalanceRead,
    LeavePolicyCreate,
    LeavePolicyRead,
    LeavePolicyUpdate,
    LeaveTypeCreate,
    LeaveTypeRead,
    LeaveTypeUpdate,
)
from app.modules.hr.permissions import (
    P_LEAVE_APPLICATION_APPROVE,
    P_LEAVE_APPLICATION_CANCEL,
    P_LEAVE_APPLICATION_CREATE,
    P_LEAVE_APPLICATION_LIST,
    P_LEAVE_APPLICATION_READ,
    P_LEAVE_APPLICATION_REJECT,
    P_LEAVE_APPLICATION_UPDATE,
    P_LEAVE_BALANCE_READ,
    P_LEAVE_POLICY_CREATE,
    P_LEAVE_POLICY_LIST,
    P_LEAVE_POLICY_READ,
    P_LEAVE_POLICY_UPDATE,
    P_LEAVE_TYPE_ARCHIVE,
    P_LEAVE_TYPE_CREATE,
    P_LEAVE_TYPE_LIST,
    P_LEAVE_TYPE_READ,
    P_LEAVE_TYPE_UPDATE,
)

router = APIRouter(tags=["hr-leave"])


# ---------------------------------------------------------------------------
# Leave types
# ---------------------------------------------------------------------------
@router.get("/leave-types", response_model=CursorPage[LeaveTypeRead])
async def list_leave_types(
    params: CursorParams = Depends(),
    search: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    include_archived: bool = Query(default=False),
    ctx: RequestContext = Depends(require(P_LEAVE_TYPE_LIST)),
    session: SessionDep = None,
):
    return await service.list_types(
        session,
        ctx,
        params,
        search=search,
        status=status_filter,
        include_archived=include_archived,
    )


@router.get("/leave-types/{leave_type_id}", response_model=LeaveTypeRead)
async def get_leave_type(
    leave_type_id: str,
    ctx: RequestContext = Depends(require(P_LEAVE_TYPE_READ)),
    session: SessionDep = None,
):
    return await service.get_type_owned(session, ctx, leave_type_id)


@router.post(
    "/leave-types", response_model=LeaveTypeRead, status_code=status.HTTP_201_CREATED
)
async def create_leave_type(
    data: LeaveTypeCreate,
    ctx: RequestContext = Depends(require(P_LEAVE_TYPE_CREATE)),
    session: SessionDep = None,
):
    return await service.create_type(session, ctx, data)


@router.patch("/leave-types/{leave_type_id}", response_model=LeaveTypeRead)
async def update_leave_type(
    leave_type_id: str,
    data: LeaveTypeUpdate,
    ctx: RequestContext = Depends(require(P_LEAVE_TYPE_UPDATE)),
    session: SessionDep = None,
):
    leave_type = await service.get_type_owned(session, ctx, leave_type_id)
    return await service.update_type(session, ctx, leave_type, data)


@router.post("/leave-types/{leave_type_id}/archive", response_model=LeaveTypeRead)
async def archive_leave_type(
    leave_type_id: str,
    data: EmployeeArchive,
    ctx: RequestContext = Depends(require(P_LEAVE_TYPE_ARCHIVE)),
    session: SessionDep = None,
):
    leave_type = await service.get_type_owned(session, ctx, leave_type_id)
    return await service.archive_type(session, ctx, leave_type, data.version)


# ---------------------------------------------------------------------------
# Leave policies
# ---------------------------------------------------------------------------
@router.get("/leave-policies", response_model=CursorPage[LeavePolicyRead])
async def list_leave_policies(
    params: CursorParams = Depends(),
    leave_type_id: str | None = Query(default=None),
    ctx: RequestContext = Depends(require(P_LEAVE_POLICY_LIST)),
    session: SessionDep = None,
):
    return await service.list_policies(
        session, ctx, params, leave_type_id=leave_type_id
    )


@router.get("/leave-policies/{policy_id}", response_model=LeavePolicyRead)
async def get_leave_policy(
    policy_id: str,
    ctx: RequestContext = Depends(require(P_LEAVE_POLICY_READ)),
    session: SessionDep = None,
):
    return await service.read_policy(session, ctx, policy_id)


@router.post(
    "/leave-policies", response_model=LeavePolicyRead, status_code=status.HTTP_201_CREATED
)
async def create_leave_policy(
    data: LeavePolicyCreate,
    ctx: RequestContext = Depends(require(P_LEAVE_POLICY_CREATE)),
    session: SessionDep = None,
):
    return await service.create_policy(session, ctx, data)


@router.patch("/leave-policies/{policy_id}", response_model=LeavePolicyRead)
async def update_leave_policy(
    policy_id: str,
    data: LeavePolicyUpdate,
    ctx: RequestContext = Depends(require(P_LEAVE_POLICY_UPDATE)),
    session: SessionDep = None,
):
    policy = await service.get_policy_owned(session, ctx, policy_id)
    return await service.update_policy(session, ctx, policy, data)


# ---------------------------------------------------------------------------
# Leave balances
# ---------------------------------------------------------------------------
@router.get("/leave-balances", response_model=list[LeaveBalanceRead])
async def get_leave_balances(
    employee_id: str = Query(...),
    academic_year_id: str | None = Query(default=None),
    ctx: RequestContext = Depends(require(P_LEAVE_BALANCE_READ)),
    session: SessionDep = None,
):
    return await service.read_balances(
        session, ctx, employee_id, academic_year_id=academic_year_id
    )


# ---------------------------------------------------------------------------
# Leave applications
# ---------------------------------------------------------------------------
@router.get("/leave-applications", response_model=CursorPage[LeaveApplicationRead])
async def list_leave_applications(
    params: CursorParams = Depends(),
    employee_id: str | None = Query(default=None),
    status_filter: LeaveApplicationStatus | None = Query(default=None, alias="status"),
    leave_type_id: str | None = Query(default=None),
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    ctx: RequestContext = Depends(require(P_LEAVE_APPLICATION_LIST)),
    session: SessionDep = None,
):
    return await service.list_applications(
        session,
        ctx,
        params,
        employee_id=employee_id,
        status=status_filter.value if status_filter else None,
        leave_type_id=leave_type_id,
        from_date=from_date,
        to_date=to_date,
    )


@router.get("/leave-applications/{application_id}", response_model=LeaveApplicationRead)
async def get_leave_application(
    application_id: str,
    ctx: RequestContext = Depends(require(P_LEAVE_APPLICATION_READ)),
    session: SessionDep = None,
):
    return await service.read_application(session, ctx, application_id)


@router.post(
    "/leave-applications",
    response_model=LeaveApplicationRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_leave_application(
    data: LeaveApplicationCreate,
    ctx: RequestContext = Depends(require(P_LEAVE_APPLICATION_CREATE)),
    session: SessionDep = None,
):
    return await service.create_application(session, ctx, data)


@router.patch("/leave-applications/{application_id}", response_model=LeaveApplicationRead)
async def update_leave_application(
    application_id: str,
    data: LeaveApplicationUpdate,
    ctx: RequestContext = Depends(require(P_LEAVE_APPLICATION_UPDATE)),
    session: SessionDep = None,
):
    application = await service.get_application_owned(session, ctx, application_id)
    return await service.update_application(session, ctx, application, data)


@router.post(
    "/leave-applications/{application_id}/approve",
    response_model=LeaveApplicationRead,
)
async def approve_leave_application(
    application_id: str,
    data: LeaveApplicationDecision,
    ctx: RequestContext = Depends(require(P_LEAVE_APPLICATION_APPROVE)),
    session: SessionDep = None,
):
    application = await service.get_application_owned(session, ctx, application_id)
    return await service.approve_application(session, ctx, application, data)


@router.post(
    "/leave-applications/{application_id}/reject",
    response_model=LeaveApplicationRead,
)
async def reject_leave_application(
    application_id: str,
    data: LeaveApplicationDecision,
    ctx: RequestContext = Depends(require(P_LEAVE_APPLICATION_REJECT)),
    session: SessionDep = None,
):
    application = await service.get_application_owned(session, ctx, application_id)
    return await service.reject_application(session, ctx, application, data)


@router.post(
    "/leave-applications/{application_id}/cancel",
    response_model=LeaveApplicationRead,
)
async def cancel_leave_application(
    application_id: str,
    data: LeaveApplicationDecision,
    ctx: RequestContext = Depends(require(P_LEAVE_APPLICATION_CANCEL)),
    session: SessionDep = None,
):
    application = await service.get_application_owned(session, ctx, application_id)
    return await service.cancel_application(session, ctx, application, data)


@router.post(
    "/leave-applications/{application_id}/withdraw",
    response_model=LeaveApplicationRead,
)
async def withdraw_leave_application(
    application_id: str,
    data: LeaveApplicationDecision,
    ctx: RequestContext = Depends(require(P_LEAVE_APPLICATION_CANCEL)),
    session: SessionDep = None,
):
    application = await service.get_application_owned(session, ctx, application_id)
    return await service.withdraw_application(session, ctx, application, data)
