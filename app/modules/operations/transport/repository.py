"""Tenant-scoped transport data access."""
from __future__ import annotations

from datetime import date

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import CursorPage, CursorParams
from app.db.repository import paginate_cursor
from app.modules.operations.enums import AssignmentStatus, EntityStatus
from app.modules.operations.transport.models import (
    StudentTransportAssignment,
    TransportRoute,
    TransportRouteAssignment,
    TransportStop,
    Vehicle,
)


def _like(value: str) -> str:
    return f"%{value.strip().lower()}%"


# --- Routes -----------------------------------------------------------------
async def get_route(session: AsyncSession, school_id: str, route_id: str) -> TransportRoute | None:
    stmt = select(TransportRoute).where(
        TransportRoute.id == route_id,
        TransportRoute.school_id == school_id,
        TransportRoute.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def get_route_by_code(
    session: AsyncSession, school_id: str, code: str
) -> TransportRoute | None:
    stmt = select(TransportRoute).where(
        TransportRoute.school_id == school_id,
        func.lower(TransportRoute.code) == code.strip().lower(),
        TransportRoute.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def list_routes(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    search: str | None = None,
    status: str | None = None,
    include_archived: bool = False,
) -> CursorPage[TransportRoute]:
    stmt = select(TransportRoute).where(
        TransportRoute.school_id == school_id,
        TransportRoute.deleted_at.is_(None),
    )
    if status:
        stmt = stmt.where(TransportRoute.status == status)
    elif not include_archived:
        stmt = stmt.where(TransportRoute.status != EntityStatus.ARCHIVED.value)
    if search:
        pattern = _like(search)
        stmt = stmt.where(
            or_(
                func.lower(TransportRoute.name).like(pattern),
                func.lower(TransportRoute.code).like(pattern),
            )
        )
    return await paginate_cursor(session, stmt, params, model=TransportRoute)


# --- Stops ------------------------------------------------------------------
async def get_stop(session: AsyncSession, school_id: str, stop_id: str) -> TransportStop | None:
    stmt = select(TransportStop).where(
        TransportStop.id == stop_id,
        TransportStop.school_id == school_id,
        TransportStop.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def get_stop_by_sequence(
    session: AsyncSession, school_id: str, route_id: str, sequence_no: int, *, exclude_id: str | None = None
) -> TransportStop | None:
    stmt = select(TransportStop).where(
        TransportStop.school_id == school_id,
        TransportStop.route_id == route_id,
        TransportStop.sequence_no == sequence_no,
        TransportStop.deleted_at.is_(None),
    )
    if exclude_id:
        stmt = stmt.where(TransportStop.id != exclude_id)
    return (await session.scalars(stmt)).first()


async def get_stop_by_name(
    session: AsyncSession, school_id: str, route_id: str, name: str, *, exclude_id: str | None = None
) -> TransportStop | None:
    stmt = select(TransportStop).where(
        TransportStop.school_id == school_id,
        TransportStop.route_id == route_id,
        func.lower(TransportStop.name) == name.strip().lower(),
        TransportStop.deleted_at.is_(None),
    )
    if exclude_id:
        stmt = stmt.where(TransportStop.id != exclude_id)
    return (await session.scalars(stmt)).first()


async def list_stops(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    route_id: str | None = None,
    search: str | None = None,
    include_archived: bool = False,
) -> CursorPage[TransportStop]:
    stmt = select(TransportStop).where(
        TransportStop.school_id == school_id,
        TransportStop.deleted_at.is_(None),
    )
    if route_id:
        stmt = stmt.where(TransportStop.route_id == route_id)
    if not include_archived:
        stmt = stmt.where(TransportStop.status != EntityStatus.ARCHIVED.value)
    if search:
        stmt = stmt.where(func.lower(TransportStop.name).like(_like(search)))
    return await paginate_cursor(session, stmt, params, model=TransportStop)


async def list_stops_by_ids(session: AsyncSession, school_id: str, ids: list[str]) -> list[TransportStop]:
    if not ids:
        return []
    stmt = select(TransportStop).where(
        TransportStop.school_id == school_id, TransportStop.id.in_(ids)
    )
    return list((await session.scalars(stmt)).all())


# --- Vehicles ---------------------------------------------------------------
async def get_vehicle(session: AsyncSession, school_id: str, vehicle_id: str) -> Vehicle | None:
    stmt = select(Vehicle).where(
        Vehicle.id == vehicle_id,
        Vehicle.school_id == school_id,
        Vehicle.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def get_vehicle_by_registration(
    session: AsyncSession, school_id: str, registration: str
) -> Vehicle | None:
    stmt = select(Vehicle).where(
        Vehicle.school_id == school_id,
        func.lower(Vehicle.registration_number) == registration.strip().lower(),
        Vehicle.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def list_vehicles(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    search: str | None = None,
    status: str | None = None,
    include_archived: bool = False,
) -> CursorPage[Vehicle]:
    stmt = select(Vehicle).where(
        Vehicle.school_id == school_id,
        Vehicle.deleted_at.is_(None),
    )
    if not include_archived:
        stmt = stmt.where(Vehicle.archived_at.is_(None))
    if status:
        stmt = stmt.where(Vehicle.status == status)
    if search:
        pattern = _like(search)
        stmt = stmt.where(
            or_(
                func.lower(Vehicle.registration_number).like(pattern),
                func.lower(func.coalesce(Vehicle.model, "")).like(pattern),
            )
        )
    return await paginate_cursor(session, stmt, params, model=Vehicle)


# --- Route assignments ------------------------------------------------------
async def get_route_assignment(
    session: AsyncSession, school_id: str, assignment_id: str
) -> TransportRouteAssignment | None:
    stmt = select(TransportRouteAssignment).where(
        TransportRouteAssignment.id == assignment_id,
        TransportRouteAssignment.school_id == school_id,
    )
    return (await session.scalars(stmt)).first()


async def find_active_route_assignment(
    session: AsyncSession, school_id: str, route_id: str, *, exclude_id: str | None = None
) -> TransportRouteAssignment | None:
    stmt = select(TransportRouteAssignment).where(
        TransportRouteAssignment.school_id == school_id,
        TransportRouteAssignment.route_id == route_id,
        TransportRouteAssignment.status == AssignmentStatus.ACTIVE.value,
    )
    if exclude_id:
        stmt = stmt.where(TransportRouteAssignment.id != exclude_id)
    return (await session.scalars(stmt)).first()


async def find_active_vehicle_assignment(
    session: AsyncSession, school_id: str, vehicle_id: str, *, exclude_id: str | None = None
) -> TransportRouteAssignment | None:
    stmt = select(TransportRouteAssignment).where(
        TransportRouteAssignment.school_id == school_id,
        TransportRouteAssignment.vehicle_id == vehicle_id,
        TransportRouteAssignment.status == AssignmentStatus.ACTIVE.value,
    )
    if exclude_id:
        stmt = stmt.where(TransportRouteAssignment.id != exclude_id)
    return (await session.scalars(stmt)).first()


async def find_active_staff_assignment(
    session: AsyncSession,
    school_id: str,
    employee_id: str,
    *,
    exclude_id: str | None = None,
) -> TransportRouteAssignment | None:
    stmt = select(TransportRouteAssignment).where(
        TransportRouteAssignment.school_id == school_id,
        TransportRouteAssignment.status == AssignmentStatus.ACTIVE.value,
        or_(
            TransportRouteAssignment.driver_employee_id == employee_id,
            TransportRouteAssignment.attendant_employee_id == employee_id,
        ),
    )
    if exclude_id:
        stmt = stmt.where(TransportRouteAssignment.id != exclude_id)
    return (await session.scalars(stmt)).first()


async def list_route_assignments(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    route_id: str | None = None,
    status: str | None = None,
) -> CursorPage[TransportRouteAssignment]:
    stmt = select(TransportRouteAssignment).where(
        TransportRouteAssignment.school_id == school_id
    )
    if route_id:
        stmt = stmt.where(TransportRouteAssignment.route_id == route_id)
    if status:
        stmt = stmt.where(TransportRouteAssignment.status == status)
    return await paginate_cursor(session, stmt, params, model=TransportRouteAssignment)


# --- Student assignments ----------------------------------------------------
async def get_student_assignment(
    session: AsyncSession, school_id: str, assignment_id: str
) -> StudentTransportAssignment | None:
    stmt = select(StudentTransportAssignment).where(
        StudentTransportAssignment.id == assignment_id,
        StudentTransportAssignment.school_id == school_id,
    )
    return (await session.scalars(stmt)).first()


async def find_active_student_assignment(
    session: AsyncSession, school_id: str, student_id: str, *, exclude_id: str | None = None
) -> StudentTransportAssignment | None:
    stmt = select(StudentTransportAssignment).where(
        StudentTransportAssignment.school_id == school_id,
        StudentTransportAssignment.student_id == student_id,
        StudentTransportAssignment.status == AssignmentStatus.ACTIVE.value,
    )
    if exclude_id:
        stmt = stmt.where(StudentTransportAssignment.id != exclude_id)
    return (await session.scalars(stmt)).first()


async def count_active_route_students(
    session: AsyncSession, school_id: str, route_id: str, *, exclude_id: str | None = None
) -> int:
    stmt = select(func.count()).select_from(StudentTransportAssignment).where(
        StudentTransportAssignment.school_id == school_id,
        StudentTransportAssignment.route_id == route_id,
        StudentTransportAssignment.status == AssignmentStatus.ACTIVE.value,
    )
    if exclude_id:
        stmt = stmt.where(StudentTransportAssignment.id != exclude_id)
    return int((await session.scalar(stmt)) or 0)


async def list_student_assignments(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    route_id: str | None = None,
    student_id: str | None = None,
    status: str | None = None,
    include_history: bool = False,
) -> CursorPage[StudentTransportAssignment]:
    stmt = select(StudentTransportAssignment).where(
        StudentTransportAssignment.school_id == school_id
    )
    if route_id:
        stmt = stmt.where(StudentTransportAssignment.route_id == route_id)
    if student_id:
        stmt = stmt.where(StudentTransportAssignment.student_id == student_id)
    if status:
        stmt = stmt.where(StudentTransportAssignment.status == status)
    elif not include_history:
        stmt = stmt.where(StudentTransportAssignment.status == AssignmentStatus.ACTIVE.value)
    return await paginate_cursor(session, stmt, params, model=StudentTransportAssignment)


async def list_active_assignments_on(
    session: AsyncSession, school_id: str, route_id: str, on_date: date
) -> int:
    stmt = select(func.count()).select_from(StudentTransportAssignment).where(
        StudentTransportAssignment.school_id == school_id,
        StudentTransportAssignment.route_id == route_id,
        StudentTransportAssignment.status == AssignmentStatus.ACTIVE.value,
        StudentTransportAssignment.effective_from <= on_date,
        or_(
            StudentTransportAssignment.effective_to.is_(None),
            StudentTransportAssignment.effective_to >= on_date,
        ),
    )
    return int((await session.scalar(stmt)) or 0)
