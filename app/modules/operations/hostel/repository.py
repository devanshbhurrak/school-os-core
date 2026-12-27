"""Tenant-scoped hostel data access."""
from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import CursorPage, CursorParams
from app.db.repository import paginate_cursor
from app.modules.operations.enums import (
    AllocationStatus,
    EntityStatus,
)
from app.modules.operations.hostel.models import (
    Hostel,
    HostelAllocation,
    HostelBed,
    HostelRoom,
)


def _like(value: str) -> str:
    return f"%{value.strip().lower()}%"


# --- Hostels ----------------------------------------------------------------
async def get_hostel(session: AsyncSession, school_id: str, hostel_id: str) -> Hostel | None:
    stmt = select(Hostel).where(
        Hostel.id == hostel_id,
        Hostel.school_id == school_id,
        Hostel.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def get_hostel_by_code(
    session: AsyncSession, school_id: str, code: str
) -> Hostel | None:
    stmt = select(Hostel).where(
        Hostel.school_id == school_id,
        func.lower(Hostel.code) == code.strip().lower(),
        Hostel.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def list_hostels(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    search: str | None = None,
    status: str | None = None,
    include_archived: bool = False,
) -> CursorPage[Hostel]:
    stmt = select(Hostel).where(
        Hostel.school_id == school_id,
        Hostel.deleted_at.is_(None),
    )
    if status:
        stmt = stmt.where(Hostel.status == status)
    elif not include_archived:
        stmt = stmt.where(Hostel.status != EntityStatus.ARCHIVED.value)
    if search:
        pattern = _like(search)
        stmt = stmt.where(
            or_(
                func.lower(Hostel.name).like(pattern),
                func.lower(Hostel.code).like(pattern),
            )
        )
    return await paginate_cursor(session, stmt, params, model=Hostel)


# --- Rooms ------------------------------------------------------------------
async def get_room(session: AsyncSession, school_id: str, room_id: str) -> HostelRoom | None:
    stmt = select(HostelRoom).where(
        HostelRoom.id == room_id,
        HostelRoom.school_id == school_id,
        HostelRoom.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def get_room_by_number(
    session: AsyncSession, school_id: str, hostel_id: str, room_number: str
) -> HostelRoom | None:
    stmt = select(HostelRoom).where(
        HostelRoom.school_id == school_id,
        HostelRoom.hostel_id == hostel_id,
        func.lower(HostelRoom.room_number) == room_number.strip().lower(),
        HostelRoom.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def list_rooms(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    hostel_id: str | None = None,
    search: str | None = None,
    include_archived: bool = False,
) -> CursorPage[HostelRoom]:
    stmt = select(HostelRoom).where(
        HostelRoom.school_id == school_id,
        HostelRoom.deleted_at.is_(None),
    )
    if hostel_id:
        stmt = stmt.where(HostelRoom.hostel_id == hostel_id)
    if not include_archived:
        stmt = stmt.where(HostelRoom.status != EntityStatus.ARCHIVED.value)
    if search:
        stmt = stmt.where(func.lower(HostelRoom.room_number).like(_like(search)))
    return await paginate_cursor(session, stmt, params, model=HostelRoom)


# --- Beds -------------------------------------------------------------------
async def get_bed(session: AsyncSession, school_id: str, bed_id: str) -> HostelBed | None:
    stmt = select(HostelBed).where(
        HostelBed.id == bed_id,
        HostelBed.school_id == school_id,
        HostelBed.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def get_bed_by_code(
    session: AsyncSession, school_id: str, room_id: str, bed_code: str
) -> HostelBed | None:
    stmt = select(HostelBed).where(
        HostelBed.school_id == school_id,
        HostelBed.room_id == room_id,
        func.lower(HostelBed.bed_code) == bed_code.strip().lower(),
        HostelBed.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def list_beds(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    room_id: str | None = None,
    status: str | None = None,
    include_archived: bool = False,
) -> CursorPage[HostelBed]:
    stmt = select(HostelBed).where(
        HostelBed.school_id == school_id,
        HostelBed.deleted_at.is_(None),
    )
    if room_id:
        stmt = stmt.where(HostelBed.room_id == room_id)
    if status:
        stmt = stmt.where(HostelBed.status == status)
    if not include_archived:
        stmt = stmt.where(HostelBed.archived_at.is_(None))
    return await paginate_cursor(session, stmt, params, model=HostelBed)


async def list_beds_by_room_ids(
    session: AsyncSession, school_id: str, room_ids: set[str]
) -> list[HostelBed]:
    if not room_ids:
        return []
    stmt = select(HostelBed).where(
        HostelBed.school_id == school_id, HostelBed.room_id.in_(room_ids)
    )
    return list((await session.scalars(stmt)).all())


async def active_allocation_bed_ids(
    session: AsyncSession, school_id: str
) -> set[str]:
    stmt = select(HostelAllocation.bed_id).where(
        HostelAllocation.school_id == school_id,
        HostelAllocation.status == AllocationStatus.ACTIVE.value,
    )
    return set((await session.scalars(stmt)).all())


# --- Allocations ------------------------------------------------------------
async def get_allocation(
    session: AsyncSession, school_id: str, allocation_id: str
) -> HostelAllocation | None:
    stmt = select(HostelAllocation).where(
        HostelAllocation.id == allocation_id,
        HostelAllocation.school_id == school_id,
    )
    return (await session.scalars(stmt)).first()


async def find_active_bed_allocation(
    session: AsyncSession, school_id: str, bed_id: str
) -> HostelAllocation | None:
    stmt = select(HostelAllocation).where(
        HostelAllocation.school_id == school_id,
        HostelAllocation.bed_id == bed_id,
        HostelAllocation.status == AllocationStatus.ACTIVE.value,
    )
    return (await session.scalars(stmt)).first()


async def find_active_student_allocation(
    session: AsyncSession, school_id: str, student_id: str
) -> HostelAllocation | None:
    stmt = select(HostelAllocation).where(
        HostelAllocation.school_id == school_id,
        HostelAllocation.student_id == student_id,
        HostelAllocation.status == AllocationStatus.ACTIVE.value,
    )
    return (await session.scalars(stmt)).first()


async def list_allocations(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    student_id: str | None = None,
    bed_id: str | None = None,
    status: str | None = None,
    include_history: bool = False,
) -> CursorPage[HostelAllocation]:
    stmt = select(HostelAllocation).where(HostelAllocation.school_id == school_id)
    if student_id:
        stmt = stmt.where(HostelAllocation.student_id == student_id)
    if bed_id:
        stmt = stmt.where(HostelAllocation.bed_id == bed_id)
    if status:
        stmt = stmt.where(HostelAllocation.status == status)
    elif not include_history:
        stmt = stmt.where(HostelAllocation.status == AllocationStatus.ACTIVE.value)
    return await paginate_cursor(session, stmt, params, model=HostelAllocation)


async def bed_room_map(
    session: AsyncSession, school_id: str, bed_ids: set[str]
) -> dict[str, tuple[HostelBed, HostelRoom | None, Hostel | None]]:
    if not bed_ids:
        return {}
    beds = (
        await session.scalars(
            select(HostelBed).where(HostelBed.school_id == school_id, HostelBed.id.in_(bed_ids))
        )
    ).all()
    room_ids = {b.room_id for b in beds}
    rooms = (
        await session.scalars(
            select(HostelRoom).where(
                HostelRoom.school_id == school_id, HostelRoom.id.in_(room_ids)
            )
        )
    ).all() if room_ids else []
    room_map = {r.id: r for r in rooms}
    hostel_ids = {r.hostel_id for r in rooms}
    hostels = (
        await session.scalars(
            select(Hostel).where(Hostel.school_id == school_id, Hostel.id.in_(hostel_ids))
        )
    ).all() if hostel_ids else []
    hostel_map = {h.id: h for h in hostels}
    result: dict[str, tuple[HostelBed, HostelRoom | None, Hostel | None]] = {}
    for bed in beds:
        room = room_map.get(bed.room_id)
        hostel = hostel_map.get(room.hostel_id) if room else None
        result[bed.id] = (bed, room, hostel)
    return result


async def count_active_allocation_for_bed(
    session: AsyncSession, school_id: str, bed_id: str
) -> int:
    stmt = select(func.count()).select_from(HostelAllocation).where(
        HostelAllocation.school_id == school_id,
        HostelAllocation.bed_id == bed_id,
        HostelAllocation.status == AllocationStatus.ACTIVE.value,
    )
    return int((await session.scalar(stmt)) or 0)
