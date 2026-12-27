"""Platform HR oversight routes — read-only aggregates, never PII.

Platform administrators do not receive employee personal data, compensation,
private employee documents or leave reasons through these routes. They see
aggregate operational counts for a school they explicitly selected.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from app.core.authz import require
from app.core.context import RequestContext
from app.core.errors import NotFoundError
from app.db.session import SessionDep
from app.modules.hr.attendance.models import StaffAttendanceRecord
from app.modules.hr.employees.models import Department, Designation, Employee
from app.modules.hr.enums import EntityStatus
from app.modules.hr.leave.models import LeaveApplication
from app.modules.platform_.hr.permissions import P_PLATFORM_HR_READ
from app.modules.platform_.hr.schemas import SchoolHrSummary

router = APIRouter(prefix="/platform/hr", tags=["platform"])


async def _school_summary(session, school_id: str) -> SchoolHrSummary:
    employee_status_rows = (
        await session.execute(
            select(Employee.status, func.count())
            .where(Employee.school_id == school_id, Employee.deleted_at.is_(None))
            .group_by(Employee.status)
        )
    ).all()
    employees_by_status = {status: int(n) for status, n in employee_status_rows}
    employee_type_rows = (
        await session.execute(
            select(Employee.employment_type, func.count())
            .where(Employee.school_id == school_id, Employee.deleted_at.is_(None))
            .group_by(Employee.employment_type)
        )
    ).all()
    employees_by_type = {etype: int(n) for etype, n in employee_type_rows}
    employees_total = sum(employees_by_status.values())

    departments_active = int(
        (
            await session.scalar(
                select(func.count())
                .select_from(Department)
                .where(
                    Department.school_id == school_id,
                    Department.deleted_at.is_(None),
                    Department.status == EntityStatus.ACTIVE.value,
                )
            )
        )
        or 0
    )
    designations_active = int(
        (
            await session.scalar(
                select(func.count())
                .select_from(Designation)
                .where(
                    Designation.school_id == school_id,
                    Designation.deleted_at.is_(None),
                    Designation.status == EntityStatus.ACTIVE.value,
                )
            )
        )
        or 0
    )
    attendance_rows = (
        await session.execute(
            select(StaffAttendanceRecord.status, func.count())
            .where(StaffAttendanceRecord.school_id == school_id)
            .group_by(StaffAttendanceRecord.status)
        )
    ).all()
    attendance_by_status = {status: int(n) for status, n in attendance_rows}
    leave_rows = (
        await session.execute(
            select(LeaveApplication.status, func.count())
            .where(
                LeaveApplication.school_id == school_id,
                LeaveApplication.deleted_at.is_(None),
            )
            .group_by(LeaveApplication.status)
        )
    ).all()
    leave_by_status = {status: int(n) for status, n in leave_rows}

    return SchoolHrSummary(
        school_id=school_id,
        employees_total=employees_total,
        employees_by_status=employees_by_status,
        employees_by_type=employees_by_type,
        departments_active=departments_active,
        designations_active=designations_active,
        staff_attendance_total=sum(attendance_by_status.values()),
        staff_attendance_by_status=attendance_by_status,
        leave_applications_total=sum(leave_by_status.values()),
        leave_applications_by_status=leave_by_status,
    )


@router.get("/schools/{school_id}/summary", response_model=SchoolHrSummary)
async def school_hr_summary(
    school_id: str,
    ctx: RequestContext = Depends(require(P_PLATFORM_HR_READ)),
    session: SessionDep = None,
) -> SchoolHrSummary:
    if not ctx.is_platform_admin or ctx.school_id != school_id:
        raise NotFoundError("The school was not found.", code="SCHOOL_NOT_FOUND")
    return await _school_summary(session, school_id)


@router.get("/overview", response_model=SchoolHrSummary)
async def hr_overview(
    ctx: RequestContext = Depends(require(P_PLATFORM_HR_READ)),
    session: SessionDep = None,
) -> SchoolHrSummary:
    """Aggregate summary for the school explicitly selected via X-School-ID."""
    if not ctx.is_platform_admin or ctx.school_id is None:
        raise NotFoundError("The school was not found.", code="SCHOOL_NOT_FOUND")
    return await _school_summary(session, ctx.school_id)
