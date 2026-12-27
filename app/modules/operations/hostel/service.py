"""Hostel business logic: configuration, bed capacity and allocation history."""
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext
from app.core.errors import ConflictError, InvalidRequestError, NotFoundError, StaleResourceError
from app.core.pagination import CursorPage, CursorParams
from app.modules.hr.employees.models import Employee
from app.modules.operations.common import advisory_lock, require_school, snapshot
from app.modules.operations.enums import (
    AllocationStatus,
    BedStatus,
    EntityStatus,
    GenderPolicy,
)
from app.modules.operations.hostel import repository
from app.modules.operations.hostel.models import (
    Hostel,
    HostelAllocation,
    HostelBed,
    HostelRoom,
)
from app.modules.operations.hostel.schemas import (
    AllocationCreate,
    AllocationEnd,
    AllocationRead,
    AllocationTransfer,
    BedCreate,
    BedRead,
    BedUpdate,
    HostelCreate,
    HostelRead,
    HostelUpdate,
    RoomCreate,
    RoomRead,
    RoomUpdate,
)
from app.modules.people.models import Person
from app.modules.platform_.audit.service import audit
from app.modules.students.models import Student

_HOSTEL_FIELDS = [
    "code",
    "name",
    "description",
    "gender_policy",
    "warden_employee_id",
    "status",
]
_ROOM_FIELDS = ["hostel_id", "building_name", "floor", "room_number", "status"]
_BED_FIELDS = ["room_id", "bed_code", "status"]
_ALLOCATION_FIELDS = [
    "student_id",
    "bed_id",
    "allocated_from",
    "allocated_to",
    "status",
]

_INACTIVE_EMPLOYEE_STATUSES = ("RESIGNED", "TERMINATED", "RETIRED", "INACTIVE")
_MALE_LABELS = {"MALE", "BOY", "BOYS"}
_FEMALE_LABELS = {"FEMALE", "GIRL", "GIRLS"}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------
async def _get_hostel_or_404(session: AsyncSession, school_id: str, hostel_id: str) -> Hostel:
    hostel = await repository.get_hostel(session, school_id, hostel_id)
    if hostel is None:
        raise NotFoundError("The hostel was not found.", code="HOSTEL_NOT_FOUND")
    return hostel


async def _get_room_or_404(session: AsyncSession, school_id: str, room_id: str) -> HostelRoom:
    room = await repository.get_room(session, school_id, room_id)
    if room is None:
        raise NotFoundError("The hostel room was not found.", code="HOSTEL_ROOM_NOT_FOUND")
    return room


async def _get_bed_or_404(session: AsyncSession, school_id: str, bed_id: str) -> HostelBed:
    bed = await repository.get_bed(session, school_id, bed_id)
    if bed is None:
        raise NotFoundError("The hostel bed was not found.", code="HOSTEL_BED_NOT_FOUND")
    return bed


async def _validate_employee(
    session: AsyncSession, school_id: str, employee_id: str
) -> Employee:
    employee = (
        await session.scalars(
            select(Employee).where(
                Employee.id == employee_id,
                Employee.school_id == school_id,
                Employee.deleted_at.is_(None),
            )
        )
    ).first()
    if employee is None:
        raise NotFoundError("The employee was not found.", code="EMPLOYEE_NOT_FOUND")
    if employee.archived_at is not None or employee.status in _INACTIVE_EMPLOYEE_STATUSES:
        raise ConflictError("The employee is not active.", code="EMPLOYEE_INACTIVE")
    return employee


async def _validate_bed_available(
    session: AsyncSession, school_id: str, bed_id: str
) -> tuple[HostelBed, HostelRoom, Hostel]:
    bed = await _get_bed_or_404(session, school_id, bed_id)
    if bed.archived_at is not None:
        raise ConflictError("The bed is archived.", code="HOSTEL_BED_ARCHIVED")
    if bed.status != BedStatus.ACTIVE.value:
        raise ConflictError("The bed is not available.", code="HOSTEL_BED_NOT_ACTIVE")
    room = await _get_room_or_404(session, school_id, bed.room_id)
    if room.archived_at is not None or room.status != EntityStatus.ACTIVE.value:
        raise ConflictError("The hostel room is not active.", code="HOSTEL_ROOM_NOT_ACTIVE")
    hostel = await _get_hostel_or_404(session, school_id, room.hostel_id)
    if hostel.archived_at is not None or hostel.status != EntityStatus.ACTIVE.value:
        raise ConflictError("The hostel is not active.", code="HOSTEL_NOT_ACTIVE")
    return bed, room, hostel


async def _validate_student(
    session: AsyncSession, school_id: str, student_id: str
) -> tuple[Student, str | None]:
    row = (
        await session.execute(
            select(Student, Person.gender)
            .join(Person, Student.person_id == Person.id)
            .where(
                Student.id == student_id,
                Student.school_id == school_id,
                Student.deleted_at.is_(None),
            )
        )
    ).first()
    if row is None:
        raise NotFoundError("The student was not found.", code="STUDENT_NOT_FOUND")
    student, gender = row
    if student.status != "ACTIVE":
        raise ConflictError(
            "Only active students can be allocated a hostel bed.", code="STUDENT_NOT_ACTIVE"
        )
    return student, gender


def _check_gender_policy(hostel: Hostel, gender: str | None) -> None:
    if hostel.gender_policy is None or hostel.gender_policy == GenderPolicy.COED.value:
        return
    if not gender:
        return
    normalized = gender.strip().upper()
    if hostel.gender_policy == GenderPolicy.BOYS.value and normalized in _FEMALE_LABELS:
        raise ConflictError(
            "This hostel does not accept the student's gender.",
            code="HOSTEL_GENDER_POLICY_VIOLATION",
        )
    if hostel.gender_policy == GenderPolicy.GIRLS.value and normalized in _MALE_LABELS:
        raise ConflictError(
            "This hostel does not accept the student's gender.",
            code="HOSTEL_GENDER_POLICY_VIOLATION",
        )


async def _employee_names(session: AsyncSession, school_id: str, ids: set[str]) -> dict[str, str]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    rows = (
        await session.execute(
            select(Employee.id, Person.first_name, Person.last_name)
            .join(Person, Employee.person_id == Person.id)
            .where(Employee.school_id == school_id, Employee.id.in_(ids))
        )
    ).all()
    return {eid: f"{first} {last}".strip() for eid, first, last in rows}


async def _student_names(
    session: AsyncSession, school_id: str, ids: set[str]
) -> dict[str, tuple[str, str]]:
    if not ids:
        return {}
    rows = (
        await session.execute(
            select(Student.id, Student.admission_number, Person.first_name, Person.last_name)
            .join(Person, Student.person_id == Person.id)
            .where(Student.school_id == school_id, Student.id.in_(ids))
        )
    ).all()
    return {sid: (f"{first} {last}".strip(), admission) for sid, admission, first, last in rows}


async def _hostel_stats(
    session: AsyncSession, school_id: str, hostel_ids: set[str]
) -> dict[str, tuple[int, int, int]]:
    """Return hostel_id -> (room_count, bed_count, occupied_beds)."""
    if not hostel_ids:
        return {}
    rooms = (
        await session.scalars(
            select(HostelRoom).where(
                HostelRoom.school_id == school_id,
                HostelRoom.hostel_id.in_(hostel_ids),
                HostelRoom.deleted_at.is_(None),
            )
        )
    ).all()
    room_to_hostel = {r.id: r.hostel_id for r in rooms}
    room_counts: dict[str, int] = {hid: 0 for hid in hostel_ids}
    for room in rooms:
        room_counts[room.hostel_id] = room_counts.get(room.hostel_id, 0) + 1
    beds = await repository.list_beds_by_room_ids(session, school_id, set(room_to_hostel))
    occupied_ids = await repository.active_allocation_bed_ids(session, school_id)
    bed_counts: dict[str, int] = {hid: 0 for hid in hostel_ids}
    occupied_counts: dict[str, int] = {hid: 0 for hid in hostel_ids}
    for bed in beds:
        if bed.archived_at is not None:
            continue
        hid = room_to_hostel[bed.room_id]
        bed_counts[hid] = bed_counts.get(hid, 0) + 1
        if bed.id in occupied_ids:
            occupied_counts[hid] = occupied_counts.get(hid, 0) + 1
    return {
        hid: (room_counts.get(hid, 0), bed_counts.get(hid, 0), occupied_counts.get(hid, 0))
        for hid in hostel_ids
    }


async def _room_stats(
    session: AsyncSession, school_id: str, rooms: list[HostelRoom]
) -> dict[str, tuple[int, int]]:
    if not rooms:
        return {}
    beds = await repository.list_beds_by_room_ids(
        session, school_id, {r.id for r in rooms}
    )
    occupied_ids = await repository.active_allocation_bed_ids(session, school_id)
    stats: dict[str, list[int]] = {r.id: [0, 0] for r in rooms}
    for bed in beds:
        if bed.archived_at is not None:
            continue
        stats[bed.room_id][0] += 1
        if bed.id in occupied_ids:
            stats[bed.room_id][1] += 1
    return {rid: (vals[0], vals[1]) for rid, vals in stats.items()}


# ---------------------------------------------------------------------------
# Hostels
# ---------------------------------------------------------------------------
async def list_hostels(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    search: str | None = None,
    status: str | None = None,
    include_archived: bool = False,
) -> CursorPage[HostelRead]:
    school_id = require_school(ctx)
    page = await repository.list_hostels(
        session, school_id, params, search=search, status=status,
        include_archived=include_archived,
    )
    names = await _employee_names(
        session, school_id, {h.warden_employee_id for h in page.items if h.warden_employee_id}
    )
    stats = await _hostel_stats(session, school_id, {h.id for h in page.items})
    items = []
    for hostel in page.items:
        rooms, beds, occupied = stats.get(hostel.id, (0, 0, 0))
        items.append(
            HostelRead.model_validate(hostel).model_copy(
                update={
                    "warden_name": names.get(hostel.warden_employee_id)
                    if hostel.warden_employee_id
                    else None,
                    "room_count": rooms,
                    "bed_count": beds,
                    "occupied_beds": occupied,
                }
            )
        )
    return CursorPage[HostelRead](
        items=items, next_cursor=page.next_cursor, has_more=page.has_more
    )


async def get_hostel(session: AsyncSession, ctx: RequestContext, hostel_id: str) -> HostelRead:
    school_id = require_school(ctx)
    hostel = await _get_hostel_or_404(session, school_id, hostel_id)
    names = await _employee_names(
        session, school_id, {hostel.warden_employee_id} if hostel.warden_employee_id else set()
    )
    stats = await _hostel_stats(session, school_id, {hostel.id})
    rooms, beds, occupied = stats.get(hostel.id, (0, 0, 0))
    return HostelRead.model_validate(hostel).model_copy(
        update={
            "warden_name": names.get(hostel.warden_employee_id)
            if hostel.warden_employee_id
            else None,
            "room_count": rooms,
            "bed_count": beds,
            "occupied_beds": occupied,
        }
    )


async def get_hostel_model(session: AsyncSession, ctx: RequestContext, hostel_id: str) -> Hostel:
    return await _get_hostel_or_404(session, require_school(ctx), hostel_id)


async def create_hostel(session: AsyncSession, ctx: RequestContext, data: HostelCreate) -> HostelRead:
    school_id = require_school(ctx)
    if await repository.get_hostel_by_code(session, school_id, data.code):
        raise ConflictError(
            "A hostel with this code already exists.", code="HOSTEL_CODE_TAKEN"
        )
    if data.warden_employee_id:
        await _validate_employee(session, school_id, data.warden_employee_id)
    hostel = Hostel(
        school_id=school_id,
        organization_id=ctx.organization_id,
        code=data.code.strip(),
        name=data.name.strip(),
        description=data.description,
        gender_policy=data.gender_policy.value if data.gender_policy else None,
        warden_employee_id=data.warden_employee_id,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(hostel)
    await session.flush()
    await audit(
        session,
        ctx,
        action="HOSTEL_CREATED",
        entity_type="hostel",
        entity_id=hostel.id,
        summary=f"Hostel {hostel.code} created",
        after=snapshot(hostel, _HOSTEL_FIELDS),
    )
    return await get_hostel(session, ctx, hostel.id)


async def update_hostel(
    session: AsyncSession, ctx: RequestContext, hostel: Hostel, data: HostelUpdate
) -> Hostel:
    if hostel.version != data.version:
        raise StaleResourceError()
    if hostel.archived_at is not None or hostel.status == EntityStatus.ARCHIVED.value:
        raise ConflictError("This hostel is archived and cannot be modified.", code="HOSTEL_ARCHIVED")
    payload = data.model_dump(exclude_unset=True, exclude={"version"})
    if payload.get("code"):
        payload["code"] = payload["code"].strip()
        other = await repository.get_hostel_by_code(session, hostel.school_id, payload["code"])
        if other is not None and other.id != hostel.id:
            raise ConflictError(
                "A hostel with this code already exists.", code="HOSTEL_CODE_TAKEN"
            )
    if payload.get("name"):
        payload["name"] = payload["name"].strip()
    if "warden_employee_id" in payload and payload["warden_employee_id"]:
        await _validate_employee(session, hostel.school_id, payload["warden_employee_id"])
    if "gender_policy" in payload and payload["gender_policy"] is not None:
        payload["gender_policy"] = payload["gender_policy"].value
    before = snapshot(hostel, _HOSTEL_FIELDS)
    for field, value in payload.items():
        setattr(hostel, field, value)
    hostel.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="HOSTEL_UPDATED",
        entity_type="hostel",
        entity_id=hostel.id,
        summary=f"Hostel {hostel.code} updated",
        before=before,
        after=snapshot(hostel, _HOSTEL_FIELDS),
    )
    return hostel


async def archive_hostel(
    session: AsyncSession, ctx: RequestContext, hostel: Hostel, version: int
) -> Hostel:
    if hostel.version != version:
        raise StaleResourceError()
    if hostel.archived_at is not None:
        raise ConflictError("This hostel is already archived.", code="HOSTEL_ALREADY_ARCHIVED")
    rooms = (
        await session.scalars(
            select(HostelRoom).where(
                HostelRoom.school_id == hostel.school_id,
                HostelRoom.hostel_id == hostel.id,
                HostelRoom.deleted_at.is_(None),
            )
        )
    ).all()
    beds = await repository.list_beds_by_room_ids(
        session, hostel.school_id, {r.id for r in rooms}
    )
    occupied_ids = await repository.active_allocation_bed_ids(session, hostel.school_id)
    if any(bed.id in occupied_ids for bed in beds):
        raise ConflictError(
            "End all active hostel allocations before archiving this hostel.",
            code="HOSTEL_IN_USE",
        )
    before = snapshot(hostel, _HOSTEL_FIELDS)
    hostel.status = EntityStatus.ARCHIVED.value
    hostel.archived_at = datetime.now(UTC)
    hostel.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="HOSTEL_ARCHIVED",
        entity_type="hostel",
        entity_id=hostel.id,
        summary=f"Hostel {hostel.code} archived",
        before=before,
        after=snapshot(hostel, _HOSTEL_FIELDS),
    )
    return hostel


# ---------------------------------------------------------------------------
# Rooms
# ---------------------------------------------------------------------------
async def _present_rooms(
    session: AsyncSession, school_id: str, rooms: list[HostelRoom]
) -> list[RoomRead]:
    if not rooms:
        return []
    hostels = {
        h.id: h
        for h in (
            await session.scalars(
                select(Hostel).where(
                    Hostel.school_id == school_id,
                    Hostel.id.in_({r.hostel_id for r in rooms}),
                )
            )
        ).all()
    }
    stats = await _room_stats(session, school_id, rooms)
    result = []
    for room in rooms:
        beds, occupied = stats.get(room.id, (0, 0))
        result.append(
            RoomRead.model_validate(room).model_copy(
                update={
                    "hostel_name": hostels[room.hostel_id].name
                    if room.hostel_id in hostels
                    else None,
                    "bed_count": beds,
                    "occupied_beds": occupied,
                }
            )
        )
    return result


async def list_rooms(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    hostel_id: str | None = None,
    search: str | None = None,
    include_archived: bool = False,
) -> CursorPage[RoomRead]:
    school_id = require_school(ctx)
    page = await repository.list_rooms(
        session, school_id, params, hostel_id=hostel_id, search=search,
        include_archived=include_archived,
    )
    items = await _present_rooms(session, school_id, page.items)
    return CursorPage[RoomRead](
        items=items, next_cursor=page.next_cursor, has_more=page.has_more
    )


async def get_room(session: AsyncSession, ctx: RequestContext, room_id: str) -> RoomRead:
    school_id = require_school(ctx)
    room = await _get_room_or_404(session, school_id, room_id)
    return (await _present_rooms(session, school_id, [room]))[0]


async def get_room_model(session: AsyncSession, ctx: RequestContext, room_id: str) -> HostelRoom:
    return await _get_room_or_404(session, require_school(ctx), room_id)


async def create_room(session: AsyncSession, ctx: RequestContext, data: RoomCreate) -> RoomRead:
    school_id = require_school(ctx)
    hostel = await _get_hostel_or_404(session, school_id, data.hostel_id)
    if hostel.archived_at is not None or hostel.status != EntityStatus.ACTIVE.value:
        raise ConflictError("The hostel is not active.", code="HOSTEL_NOT_ACTIVE")
    room_number = data.room_number.strip()
    if await repository.get_room_by_number(session, school_id, hostel.id, room_number):
        raise ConflictError(
            "A room with this number already exists in this hostel.",
            code="HOSTEL_ROOM_NUMBER_TAKEN",
        )
    room = HostelRoom(
        school_id=school_id,
        organization_id=ctx.organization_id,
        hostel_id=hostel.id,
        building_name=data.building_name,
        floor=data.floor,
        room_number=room_number,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(room)
    await session.flush()
    await audit(
        session,
        ctx,
        action="HOSTEL_ROOM_CREATED",
        entity_type="hostel_room",
        entity_id=room.id,
        summary=f"Hostel room {room.room_number} created",
        after=snapshot(room, _ROOM_FIELDS),
    )
    return (await _present_rooms(session, school_id, [room]))[0]


async def update_room(
    session: AsyncSession, ctx: RequestContext, room: HostelRoom, data: RoomUpdate
) -> HostelRoom:
    if room.version != data.version:
        raise StaleResourceError()
    if room.archived_at is not None or room.status == EntityStatus.ARCHIVED.value:
        raise ConflictError("This room is archived and cannot be modified.", code="ROOM_ARCHIVED")
    payload = data.model_dump(exclude_unset=True, exclude={"version"})
    if payload.get("room_number"):
        payload["room_number"] = payload["room_number"].strip()
        other = await repository.get_room_by_number(
            session, room.school_id, room.hostel_id, payload["room_number"]
        )
        if other is not None and other.id != room.id:
            raise ConflictError(
                "A room with this number already exists in this hostel.",
                code="HOSTEL_ROOM_NUMBER_TAKEN",
            )
    before = snapshot(room, _ROOM_FIELDS)
    for field, value in payload.items():
        setattr(room, field, value)
    room.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="HOSTEL_ROOM_UPDATED",
        entity_type="hostel_room",
        entity_id=room.id,
        summary=f"Hostel room {room.room_number} updated",
        before=before,
        after=snapshot(room, _ROOM_FIELDS),
    )
    return room


async def archive_room(
    session: AsyncSession, ctx: RequestContext, room: HostelRoom, version: int
) -> RoomRead:
    if room.version != version:
        raise StaleResourceError()
    if room.archived_at is not None:
        raise ConflictError("This room is already archived.", code="ROOM_ALREADY_ARCHIVED")
    beds = await repository.list_beds_by_room_ids(session, room.school_id, {room.id})
    occupied_ids = await repository.active_allocation_bed_ids(session, room.school_id)
    if any(bed.id in occupied_ids for bed in beds):
        raise ConflictError(
            "End all active allocations in this room before archiving it.",
            code="HOSTEL_ROOM_IN_USE",
        )
    before = snapshot(room, _ROOM_FIELDS)
    room.status = EntityStatus.ARCHIVED.value
    room.archived_at = datetime.now(UTC)
    room.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="HOSTEL_ROOM_ARCHIVED",
        entity_type="hostel_room",
        entity_id=room.id,
        summary=f"Hostel room {room.room_number} archived",
        before=before,
        after=snapshot(room, _ROOM_FIELDS),
    )
    return (await _present_rooms(session, room.school_id, [room]))[0]


# ---------------------------------------------------------------------------
# Beds
# ---------------------------------------------------------------------------
async def _present_beds(
    session: AsyncSession, school_id: str, beds: list[HostelBed]
) -> list[BedRead]:
    if not beds:
        return []
    mapping = await repository.bed_room_map(session, school_id, {b.id for b in beds})
    occupied = await repository.active_allocation_bed_ids(session, school_id)
    result = []
    for bed in beds:
        _, room, hostel = mapping.get(bed.id, (bed, None, None))
        result.append(
            BedRead.model_validate(bed).model_copy(
                update={
                    "room_number": room.room_number if room else None,
                    "hostel_id": hostel.id if hostel else None,
                    "hostel_name": hostel.name if hostel else None,
                    "occupied": bed.id in occupied,
                }
            )
        )
    return result


async def list_beds(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    room_id: str | None = None,
    status: str | None = None,
    include_archived: bool = False,
) -> CursorPage[BedRead]:
    school_id = require_school(ctx)
    page = await repository.list_beds(
        session, school_id, params, room_id=room_id, status=status,
        include_archived=include_archived,
    )
    items = await _present_beds(session, school_id, page.items)
    return CursorPage[BedRead](items=items, next_cursor=page.next_cursor, has_more=page.has_more)


async def get_bed(session: AsyncSession, ctx: RequestContext, bed_id: str) -> BedRead:
    school_id = require_school(ctx)
    bed = await _get_bed_or_404(session, school_id, bed_id)
    return (await _present_beds(session, school_id, [bed]))[0]


async def get_bed_model(session: AsyncSession, ctx: RequestContext, bed_id: str) -> HostelBed:
    return await _get_bed_or_404(session, require_school(ctx), bed_id)


async def create_bed(session: AsyncSession, ctx: RequestContext, data: BedCreate) -> BedRead:
    school_id = require_school(ctx)
    room = await _get_room_or_404(session, school_id, data.room_id)
    if room.archived_at is not None or room.status != EntityStatus.ACTIVE.value:
        raise ConflictError("The room is not active.", code="HOSTEL_ROOM_NOT_ACTIVE")
    bed_code = data.bed_code.strip()
    if await repository.get_bed_by_code(session, school_id, room.id, bed_code):
        raise ConflictError(
            "A bed with this code already exists in this room.", code="HOSTEL_BED_CODE_TAKEN"
        )
    bed = HostelBed(
        school_id=school_id,
        organization_id=ctx.organization_id,
        room_id=room.id,
        bed_code=bed_code,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(bed)
    await session.flush()
    await audit(
        session,
        ctx,
        action="HOSTEL_BED_CREATED",
        entity_type="hostel_bed",
        entity_id=bed.id,
        summary=f"Hostel bed {bed.bed_code} created",
        after=snapshot(bed, _BED_FIELDS),
    )
    return (await _present_beds(session, school_id, [bed]))[0]


async def update_bed(
    session: AsyncSession, ctx: RequestContext, bed: HostelBed, data: BedUpdate
) -> HostelBed:
    if bed.version != data.version:
        raise StaleResourceError()
    if bed.archived_at is not None:
        raise ConflictError("This bed is archived and cannot be modified.", code="BED_ARCHIVED")
    payload = data.model_dump(exclude_unset=True, exclude={"version"})
    if payload.get("bed_code"):
        payload["bed_code"] = payload["bed_code"].strip()
        other = await repository.get_bed_by_code(
            session, bed.school_id, bed.room_id, payload["bed_code"]
        )
        if other is not None and other.id != bed.id:
            raise ConflictError(
                "A bed with this code already exists in this room.", code="HOSTEL_BED_CODE_TAKEN"
            )
    if payload.get("status") is not None:
        new_status = payload["status"].value
        if new_status != BedStatus.ACTIVE.value and await repository.find_active_bed_allocation(
            session, bed.school_id, bed.id
        ):
            raise ConflictError(
                "End the active allocation before changing this bed's status.",
                code="HOSTEL_BED_OCCUPIED",
            )
        payload["status"] = new_status
    before = snapshot(bed, _BED_FIELDS)
    for field, value in payload.items():
        setattr(bed, field, value)
    bed.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="HOSTEL_BED_UPDATED",
        entity_type="hostel_bed",
        entity_id=bed.id,
        summary=f"Hostel bed {bed.bed_code} updated",
        before=before,
        after=snapshot(bed, _BED_FIELDS),
    )
    return bed


async def archive_bed(
    session: AsyncSession, ctx: RequestContext, bed: HostelBed, version: int
) -> BedRead:
    if bed.version != version:
        raise StaleResourceError()
    if bed.archived_at is not None:
        raise ConflictError("This bed is already archived.", code="BED_ALREADY_ARCHIVED")
    if await repository.find_active_bed_allocation(session, bed.school_id, bed.id):
        raise ConflictError(
            "End the active allocation before archiving this bed.",
            code="HOSTEL_BED_OCCUPIED",
        )
    before = snapshot(bed, _BED_FIELDS)
    bed.status = BedStatus.INACTIVE.value
    bed.archived_at = datetime.now(UTC)
    bed.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="HOSTEL_BED_ARCHIVED",
        entity_type="hostel_bed",
        entity_id=bed.id,
        summary=f"Hostel bed {bed.bed_code} archived",
        before=before,
        after=snapshot(bed, _BED_FIELDS),
    )
    return (await _present_beds(session, bed.school_id, [bed]))[0]


# ---------------------------------------------------------------------------
# Allocations
# ---------------------------------------------------------------------------
async def _present_allocations(
    session: AsyncSession, school_id: str, rows: list[HostelAllocation]
) -> list[AllocationRead]:
    if not rows:
        return []
    mapping = await repository.bed_room_map(session, school_id, {r.bed_id for r in rows})
    names = await _student_names(session, school_id, {r.student_id for r in rows})
    result = []
    for row in rows:
        bed, room, hostel = mapping.get(row.bed_id, (None, None, None))
        name, admission = names.get(row.student_id, (None, None))
        result.append(
            AllocationRead.model_validate(row).model_copy(
                update={
                    "student_name": name,
                    "admission_number": admission,
                    "bed_code": bed.bed_code if bed else None,
                    "room_id": room.id if room else None,
                    "room_number": room.room_number if room else None,
                    "hostel_id": hostel.id if hostel else None,
                    "hostel_name": hostel.name if hostel else None,
                }
            )
        )
    return result


async def list_allocations(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    student_id: str | None = None,
    bed_id: str | None = None,
    status: str | None = None,
    include_history: bool = False,
) -> CursorPage[AllocationRead]:
    school_id = require_school(ctx)
    page = await repository.list_allocations(
        session,
        school_id,
        params,
        student_id=student_id,
        bed_id=bed_id,
        status=status,
        include_history=include_history,
    )
    items = await _present_allocations(session, school_id, page.items)
    return CursorPage[AllocationRead](
        items=items, next_cursor=page.next_cursor, has_more=page.has_more
    )


async def get_allocation(
    session: AsyncSession, ctx: RequestContext, allocation_id: str
) -> AllocationRead:
    return (
        await _present_allocations(
            session, await get_allocation_model(session, ctx, allocation_id)
        )
    )[0]


async def get_allocation_model(
    session: AsyncSession, ctx: RequestContext, allocation_id: str
) -> HostelAllocation:
    school_id = require_school(ctx)
    allocation = await repository.get_allocation(session, school_id, allocation_id)
    if allocation is None:
        raise NotFoundError(
            "The hostel allocation was not found.", code="HOSTEL_ALLOCATION_NOT_FOUND"
        )
    return allocation


async def _present_one_allocation(
    session: AsyncSession, allocation: HostelAllocation
) -> AllocationRead:
    return (
        await _present_allocations(session, allocation.school_id, [allocation])
    )[0]


async def create_allocation(
    session: AsyncSession, ctx: RequestContext, data: AllocationCreate
) -> AllocationRead:
    school_id = require_school(ctx)
    student, gender = await _validate_student(session, school_id, data.student_id)
    bed, room, hostel = await _validate_bed_available(session, school_id, data.bed_id)
    _check_gender_policy(hostel, gender)
    await advisory_lock(session, f"hostel-bed:{school_id}:{bed.id}")
    await advisory_lock(session, f"hostel-student:{school_id}:{student.id}")
    if await repository.find_active_bed_allocation(session, school_id, bed.id):
        raise ConflictError(
            "This bed is already occupied.", code="HOSTEL_BED_ALREADY_OCCUPIED"
        )
    if await repository.find_active_student_allocation(session, school_id, student.id):
        raise ConflictError(
            "This student already has an active hostel allocation.",
            code="HOSTEL_STUDENT_ALREADY_ALLOCATED",
        )
    allocation = HostelAllocation(
        school_id=school_id,
        organization_id=ctx.organization_id,
        student_id=student.id,
        bed_id=bed.id,
        allocated_from=data.allocated_from,
        notes=data.notes,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(allocation)
    await session.flush()
    await audit(
        session,
        ctx,
        action="HOSTEL_ALLOCATION_CREATED",
        entity_type="hostel_allocation",
        entity_id=allocation.id,
        summary="Student allocated to hostel bed",
        after=snapshot(allocation, _ALLOCATION_FIELDS),
    )
    return await _present_one_allocation(session, allocation)


async def transfer_allocation(
    session: AsyncSession,
    ctx: RequestContext,
    allocation: HostelAllocation,
    data: AllocationTransfer,
) -> AllocationRead:
    if allocation.version != data.version:
        raise StaleResourceError()
    if allocation.status != AllocationStatus.ACTIVE.value:
        raise ConflictError(
            "Only an active allocation can be transferred.", code="HOSTEL_ALLOCATION_NOT_ACTIVE"
        )
    if data.transfer_date < allocation.allocated_from:
        raise InvalidRequestError(
            "The transfer date cannot be before the allocation start date.",
            code="INVALID_DATE_RANGE",
        )
    if data.new_bed_id == allocation.bed_id:
        raise InvalidRequestError(
            "Choose a different bed for the transfer.", code="HOSTEL_TRANSFER_SAME_BED"
        )
    school_id = allocation.school_id
    new_bed, _, new_hostel = await _validate_bed_available(session, school_id, data.new_bed_id)
    student, gender = await _validate_student(session, school_id, allocation.student_id)
    _check_gender_policy(new_hostel, gender)
    await advisory_lock(session, f"hostel-bed:{school_id}:{new_bed.id}")
    await advisory_lock(session, f"hostel-student:{school_id}:{student.id}")
    if await repository.find_active_bed_allocation(session, school_id, new_bed.id):
        raise ConflictError(
            "The destination bed is already occupied.", code="HOSTEL_BED_ALREADY_OCCUPIED"
        )
    new_allocation = HostelAllocation(
        school_id=school_id,
        organization_id=ctx.organization_id,
        student_id=allocation.student_id,
        bed_id=new_bed.id,
        allocated_from=data.transfer_date,
        notes=data.notes,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    before = snapshot(allocation, _ALLOCATION_FIELDS)
    allocation.status = AllocationStatus.ENDED.value
    allocation.allocated_to = data.transfer_date
    allocation.updated_by_id = ctx.user_id
    session.add(new_allocation)
    await session.flush()
    await audit(
        session,
        ctx,
        action="HOSTEL_ALLOCATION_TRANSFERRED",
        entity_type="hostel_allocation",
        entity_id=allocation.id,
        summary=f"Hostel allocation transferred to bed {new_bed.bed_code}",
        before=before,
        after={
            **snapshot(allocation, _ALLOCATION_FIELDS),
            "new_allocation_id": new_allocation.id,
            "new_bed_id": new_bed.id,
            "transfer_date": str(data.transfer_date),
        },
    )
    await audit(
        session,
        ctx,
        action="HOSTEL_ALLOCATION_CREATED",
        entity_type="hostel_allocation",
        entity_id=new_allocation.id,
        summary="Hostel allocation created by transfer",
        after={**snapshot(new_allocation, _ALLOCATION_FIELDS), "transferred_from_id": allocation.id},
    )
    return await _present_one_allocation(session, new_allocation)


async def end_allocation(
    session: AsyncSession,
    ctx: RequestContext,
    allocation: HostelAllocation,
    data: AllocationEnd,
) -> AllocationRead:
    if allocation.version != data.version:
        raise StaleResourceError()
    if allocation.status != AllocationStatus.ACTIVE.value:
        raise ConflictError(
            "This allocation is already ended.", code="HOSTEL_ALLOCATION_ALREADY_ENDED"
        )
    if data.allocated_to < allocation.allocated_from:
        raise InvalidRequestError(
            "The end date cannot be before the allocation start date.",
            code="INVALID_DATE_RANGE",
        )
    before = snapshot(allocation, _ALLOCATION_FIELDS)
    allocation.status = AllocationStatus.ENDED.value
    allocation.allocated_to = data.allocated_to
    if data.notes is not None:
        allocation.notes = data.notes
    allocation.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="HOSTEL_ALLOCATION_ENDED",
        entity_type="hostel_allocation",
        entity_id=allocation.id,
        summary="Hostel allocation ended",
        before=before,
        after=snapshot(allocation, _ALLOCATION_FIELDS),
    )
    return await _present_one_allocation(session, allocation)
