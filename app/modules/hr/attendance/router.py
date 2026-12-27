"""Staff attendance routes."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query, status

from app.core.authz import require
from app.core.context import RequestContext
from app.core.pagination import CursorPage, CursorParams
from app.db.session import SessionDep
from app.modules.hr.attendance import service
from app.modules.hr.attendance.schemas import (
    CorrectionCreate,
    CorrectionDecision,
    CorrectionRead,
    StaffAttendanceCreate,
    StaffAttendanceRead,
    StaffAttendanceUpdate,
)
from app.modules.hr.enums import StaffAttendanceStatus
from app.modules.hr.permissions import (
    P_STAFF_ATTENDANCE_CORRECTION_CREATE,
    P_STAFF_ATTENDANCE_CORRECTION_REVIEW,
    P_STAFF_ATTENDANCE_CREATE,
    P_STAFF_ATTENDANCE_LIST,
    P_STAFF_ATTENDANCE_READ,
    P_STAFF_ATTENDANCE_UPDATE,
)

router = APIRouter(prefix="/staff-attendance", tags=["hr-staff-attendance"])


@router.get("", response_model=CursorPage[StaffAttendanceRead])
async def list_staff_attendance(
    params: CursorParams = Depends(),
    employee_id: str | None = Query(default=None),
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    status_filter: StaffAttendanceStatus | None = Query(default=None, alias="status"),
    department_id: str | None = Query(default=None),
    ctx: RequestContext = Depends(require(P_STAFF_ATTENDANCE_LIST)),
    session: SessionDep = None,
):
    return await service.list_records(
        session,
        ctx,
        params,
        employee_id=employee_id,
        from_date=from_date,
        to_date=to_date,
        status=status_filter.value if status_filter else None,
        department_id=department_id,
    )


@router.post(
    "", response_model=StaffAttendanceRead, status_code=status.HTTP_201_CREATED
)
async def create_staff_attendance(
    data: StaffAttendanceCreate,
    ctx: RequestContext = Depends(require(P_STAFF_ATTENDANCE_CREATE)),
    session: SessionDep = None,
):
    return await service.create_record(session, ctx, data)


@router.get("/corrections", response_model=CursorPage[CorrectionRead])
async def list_corrections(
    params: CursorParams = Depends(),
    status_filter: str | None = Query(default=None, alias="status"),
    record_id: str | None = Query(default=None),
    ctx: RequestContext = Depends(require(P_STAFF_ATTENDANCE_READ)),
    session: SessionDep = None,
):
    return await service.list_corrections(
        session, ctx, params, status=status_filter, record_id=record_id
    )


@router.get("/corrections/{correction_id}", response_model=CorrectionRead)
async def get_correction(
    correction_id: str,
    ctx: RequestContext = Depends(require(P_STAFF_ATTENDANCE_READ)),
    session: SessionDep = None,
):
    return await service.read_correction(session, ctx, correction_id)


@router.post("/corrections/{correction_id}/approve", response_model=CorrectionRead)
async def approve_correction(
    correction_id: str,
    data: CorrectionDecision,
    ctx: RequestContext = Depends(require(P_STAFF_ATTENDANCE_CORRECTION_REVIEW)),
    session: SessionDep = None,
):
    correction = await service.get_correction_owned(
        session, ctx, correction_id, for_update=True
    )
    return await service.approve_correction(session, ctx, correction, data)


@router.post("/corrections/{correction_id}/reject", response_model=CorrectionRead)
async def reject_correction(
    correction_id: str,
    data: CorrectionDecision,
    ctx: RequestContext = Depends(require(P_STAFF_ATTENDANCE_CORRECTION_REVIEW)),
    session: SessionDep = None,
):
    correction = await service.get_correction_owned(
        session, ctx, correction_id, for_update=True
    )
    return await service.reject_correction(session, ctx, correction, data)


@router.get("/{record_id}", response_model=StaffAttendanceRead)
async def get_staff_attendance(
    record_id: str,
    ctx: RequestContext = Depends(require(P_STAFF_ATTENDANCE_READ)),
    session: SessionDep = None,
):
    return await service.read_record(session, ctx, record_id)


@router.patch("/{record_id}", response_model=StaffAttendanceRead)
async def update_staff_attendance(
    record_id: str,
    data: StaffAttendanceUpdate,
    ctx: RequestContext = Depends(require(P_STAFF_ATTENDANCE_UPDATE)),
    session: SessionDep = None,
):
    record = await service.get_record_owned(session, ctx, record_id)
    return await service.update_record(session, ctx, record, data)


@router.post(
    "/{record_id}/corrections",
    response_model=CorrectionRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_correction(
    record_id: str,
    data: CorrectionCreate,
    ctx: RequestContext = Depends(require(P_STAFF_ATTENDANCE_CORRECTION_CREATE)),
    session: SessionDep = None,
):
    record = await service.get_record_owned(session, ctx, record_id)
    return await service.create_correction(session, ctx, record, data)
