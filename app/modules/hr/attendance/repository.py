"""Staff attendance data access — school-scoped."""
from __future__ import annotations

from datetime import date

from sqlalchemy import exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import CursorPage, CursorParams
from app.db.repository import paginate_cursor
from app.modules.hr.attendance.models import (
    StaffAttendanceCorrection,
    StaffAttendanceRecord,
)
from app.modules.hr.employees.models import EmployeeAssignment
from app.modules.hr.enums import EmployeeAssignmentStatus


async def get_record(
    session: AsyncSession,
    school_id: str,
    record_id: str,
    *,
    for_update: bool = False,
) -> StaffAttendanceRecord | None:
    stmt = select(StaffAttendanceRecord).where(
        StaffAttendanceRecord.id == record_id,
        StaffAttendanceRecord.school_id == school_id,
    )
    if for_update:
        stmt = stmt.with_for_update()
    return (await session.scalars(stmt)).first()


async def get_record_by_employee_date(
    session: AsyncSession, school_id: str, employee_id: str, attendance_date: date
) -> StaffAttendanceRecord | None:
    stmt = select(StaffAttendanceRecord).where(
        StaffAttendanceRecord.school_id == school_id,
        StaffAttendanceRecord.employee_id == employee_id,
        StaffAttendanceRecord.attendance_date == attendance_date,
    )
    return (await session.scalars(stmt)).first()


async def list_records(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    employee_id: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    status: str | None = None,
    department_id: str | None = None,
) -> CursorPage[StaffAttendanceRecord]:
    stmt = select(StaffAttendanceRecord).where(
        StaffAttendanceRecord.school_id == school_id
    )
    if employee_id:
        stmt = stmt.where(StaffAttendanceRecord.employee_id == employee_id)
    if from_date:
        stmt = stmt.where(StaffAttendanceRecord.attendance_date >= from_date)
    if to_date:
        stmt = stmt.where(StaffAttendanceRecord.attendance_date <= to_date)
    if status:
        stmt = stmt.where(StaffAttendanceRecord.status == status)
    if department_id:
        stmt = stmt.where(
            exists(
                select(EmployeeAssignment.id).where(
                    EmployeeAssignment.employee_id == StaffAttendanceRecord.employee_id,
                    EmployeeAssignment.school_id == school_id,
                    EmployeeAssignment.department_id == department_id,
                    EmployeeAssignment.status == EmployeeAssignmentStatus.ACTIVE.value,
                    EmployeeAssignment.deleted_at.is_(None),
                    EmployeeAssignment.start_date <= StaffAttendanceRecord.attendance_date,
                    or_(
                        EmployeeAssignment.end_date.is_(None),
                        EmployeeAssignment.end_date >= StaffAttendanceRecord.attendance_date,
                    ),
                )
            )
        )
    return await paginate_cursor(session, stmt, params, model=StaffAttendanceRecord)


async def get_correction(
    session: AsyncSession,
    school_id: str,
    correction_id: str,
    *,
    for_update: bool = False,
) -> StaffAttendanceCorrection | None:
    stmt = select(StaffAttendanceCorrection).where(
        StaffAttendanceCorrection.id == correction_id,
        StaffAttendanceCorrection.school_id == school_id,
    )
    if for_update:
        stmt = stmt.with_for_update()
    return (await session.scalars(stmt)).first()


async def get_pending_correction(
    session: AsyncSession, school_id: str, record_id: str
) -> StaffAttendanceCorrection | None:
    stmt = select(StaffAttendanceCorrection).where(
        StaffAttendanceCorrection.school_id == school_id,
        StaffAttendanceCorrection.attendance_record_id == record_id,
        StaffAttendanceCorrection.status == "PENDING",
    )
    return (await session.scalars(stmt)).first()


async def list_corrections(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    status: str | None = None,
    record_id: str | None = None,
) -> CursorPage[StaffAttendanceCorrection]:
    stmt = select(StaffAttendanceCorrection).where(
        StaffAttendanceCorrection.school_id == school_id
    )
    if status:
        stmt = stmt.where(StaffAttendanceCorrection.status == status)
    if record_id:
        stmt = stmt.where(StaffAttendanceCorrection.attendance_record_id == record_id)
    return await paginate_cursor(session, stmt, params, model=StaffAttendanceCorrection)
