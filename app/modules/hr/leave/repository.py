"""Leave management data access — school-scoped."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import CursorPage, CursorParams
from app.db.repository import paginate_cursor
from app.modules.hr.enums import (
    EntityStatus,
    LeaveApplicationStatus,
)
from app.modules.hr.leave.models import LeaveApplication, LeavePolicy, LeaveType


# ---------------------------------------------------------------------------
# Leave types
# ---------------------------------------------------------------------------
async def get_type(
    session: AsyncSession, school_id: str, leave_type_id: str
) -> LeaveType | None:
    stmt = select(LeaveType).where(
        LeaveType.id == leave_type_id,
        LeaveType.school_id == school_id,
        LeaveType.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def get_type_by_code(
    session: AsyncSession, school_id: str, code: str
) -> LeaveType | None:
    stmt = select(LeaveType).where(
        LeaveType.school_id == school_id,
        func.lower(LeaveType.code) == code.strip().lower(),
        LeaveType.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def list_types(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    search: str | None = None,
    status: str | None = None,
    include_archived: bool = False,
) -> CursorPage[LeaveType]:
    stmt = select(LeaveType).where(
        LeaveType.school_id == school_id,
        LeaveType.deleted_at.is_(None),
    )
    if status:
        stmt = stmt.where(LeaveType.status == status)
    elif not include_archived:
        stmt = stmt.where(LeaveType.status == EntityStatus.ACTIVE.value)
    if search:
        pattern = f"%{search.strip().lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(LeaveType.name).like(pattern),
                func.lower(LeaveType.code).like(pattern),
            )
        )
    return await paginate_cursor(session, stmt, params, model=LeaveType)


# ---------------------------------------------------------------------------
# Leave policies
# ---------------------------------------------------------------------------
async def get_policy(
    session: AsyncSession, school_id: str, policy_id: str
) -> LeavePolicy | None:
    stmt = select(LeavePolicy).where(
        LeavePolicy.id == policy_id,
        LeavePolicy.school_id == school_id,
        LeavePolicy.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def list_policies(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    leave_type_id: str | None = None,
) -> CursorPage[LeavePolicy]:
    stmt = select(LeavePolicy).where(
        LeavePolicy.school_id == school_id,
        LeavePolicy.deleted_at.is_(None),
    )
    if leave_type_id:
        stmt = stmt.where(LeavePolicy.leave_type_id == leave_type_id)
    return await paginate_cursor(session, stmt, params, model=LeavePolicy)


async def get_effective_policy(
    session: AsyncSession, school_id: str, leave_type_id: str, on_date: date
) -> LeavePolicy | None:
    stmt = (
        select(LeavePolicy)
        .where(
            LeavePolicy.school_id == school_id,
            LeavePolicy.leave_type_id == leave_type_id,
            LeavePolicy.deleted_at.is_(None),
            LeavePolicy.effective_from <= on_date,
            or_(
                LeavePolicy.effective_to.is_(None),
                LeavePolicy.effective_to >= on_date,
            ),
        )
        .order_by(LeavePolicy.effective_from.desc())
        .limit(1)
    )
    return (await session.scalars(stmt)).first()


async def has_overlapping_policy(
    session: AsyncSession,
    school_id: str,
    leave_type_id: str,
    effective_from: date,
    effective_to: date | None,
    *,
    exclude_id: str | None = None,
) -> bool:
    stmt = select(LeavePolicy.id).where(
        LeavePolicy.school_id == school_id,
        LeavePolicy.leave_type_id == leave_type_id,
        LeavePolicy.deleted_at.is_(None),
        or_(LeavePolicy.effective_to.is_(None), LeavePolicy.effective_to >= effective_from),
        LeavePolicy.effective_from <= (effective_to or date.max),
    )
    if exclude_id:
        stmt = stmt.where(LeavePolicy.id != exclude_id)
    return (await session.scalars(stmt)).first() is not None


# ---------------------------------------------------------------------------
# Leave applications
# ---------------------------------------------------------------------------
async def get_application(
    session: AsyncSession, school_id: str, application_id: str
) -> LeaveApplication | None:
    stmt = select(LeaveApplication).where(
        LeaveApplication.id == application_id,
        LeaveApplication.school_id == school_id,
        LeaveApplication.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def list_applications(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    employee_id: str | None = None,
    status: str | None = None,
    leave_type_id: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
) -> CursorPage[LeaveApplication]:
    stmt = select(LeaveApplication).where(
        LeaveApplication.school_id == school_id,
        LeaveApplication.deleted_at.is_(None),
    )
    if employee_id:
        stmt = stmt.where(LeaveApplication.employee_id == employee_id)
    if status:
        stmt = stmt.where(LeaveApplication.status == status)
    if leave_type_id:
        stmt = stmt.where(LeaveApplication.leave_type_id == leave_type_id)
    if from_date:
        stmt = stmt.where(LeaveApplication.end_date >= from_date)
    if to_date:
        stmt = stmt.where(LeaveApplication.start_date <= to_date)
    return await paginate_cursor(session, stmt, params, model=LeaveApplication)


async def has_overlapping_application(
    session: AsyncSession,
    school_id: str,
    employee_id: str,
    start_date: date,
    end_date: date,
    *,
    exclude_id: str | None = None,
) -> bool:
    stmt = select(LeaveApplication.id).where(
        LeaveApplication.school_id == school_id,
        LeaveApplication.employee_id == employee_id,
        LeaveApplication.deleted_at.is_(None),
        LeaveApplication.status.in_(
            [
                LeaveApplicationStatus.PENDING.value,
                LeaveApplicationStatus.APPROVED.value,
            ]
        ),
        LeaveApplication.start_date <= end_date,
        LeaveApplication.end_date >= start_date,
    )
    if exclude_id:
        stmt = stmt.where(LeaveApplication.id != exclude_id)
    return (await session.scalars(stmt)).first() is not None


async def sum_days(
    session: AsyncSession,
    school_id: str,
    employee_id: str,
    leave_type_id: str,
    academic_year_start: date,
    academic_year_end: date,
    *,
    status: str | None = None,
    exclude_id: str | None = None,
) -> Decimal:
    stmt = select(func.coalesce(func.sum(LeaveApplication.total_days), 0)).where(
        LeaveApplication.school_id == school_id,
        LeaveApplication.employee_id == employee_id,
        LeaveApplication.leave_type_id == leave_type_id,
        LeaveApplication.deleted_at.is_(None),
        LeaveApplication.start_date >= academic_year_start,
        LeaveApplication.end_date <= academic_year_end,
    )
    if status is not None:
        stmt = stmt.where(LeaveApplication.status == status)
    else:
        stmt = stmt.where(
            LeaveApplication.status.in_(
                [
                    LeaveApplicationStatus.PENDING.value,
                    LeaveApplicationStatus.APPROVED.value,
                ]
            )
        )
    if exclude_id:
        stmt = stmt.where(LeaveApplication.id != exclude_id)
    return Decimal(await session.scalar(stmt) or 0)
