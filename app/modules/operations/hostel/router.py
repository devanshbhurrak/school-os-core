"""Hostel configuration, bed and allocation routes."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status

from app.core.authz import require
from app.core.context import RequestContext
from app.core.pagination import CursorPage, CursorParams
from app.db.session import SessionDep
from app.modules.operations.enums import (
    AllocationStatus,
    BedStatus,
    EntityStatus,
)
from app.modules.operations.hostel import service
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
    VersionedAction,
)
from app.modules.operations.permissions import (
    P_ALLOCATION_CREATE,
    P_ALLOCATION_END,
    P_ALLOCATION_LIST,
    P_ALLOCATION_READ,
    P_ALLOCATION_TRANSFER,
    P_HOSTEL_ARCHIVE,
    P_HOSTEL_BED_ARCHIVE,
    P_HOSTEL_BED_CREATE,
    P_HOSTEL_BED_LIST,
    P_HOSTEL_BED_READ,
    P_HOSTEL_BED_UPDATE,
    P_HOSTEL_CREATE,
    P_HOSTEL_LIST,
    P_HOSTEL_READ,
    P_HOSTEL_ROOM_ARCHIVE,
    P_HOSTEL_ROOM_CREATE,
    P_HOSTEL_ROOM_LIST,
    P_HOSTEL_ROOM_READ,
    P_HOSTEL_ROOM_UPDATE,
    P_HOSTEL_UPDATE,
)

router = APIRouter(prefix="/hostel", tags=["operations-hostel"])


# --- Hostels ----------------------------------------------------------------
@router.get("/hostels", response_model=CursorPage[HostelRead])
async def list_hostels(
    params: CursorParams = Depends(),
    search: str | None = Query(default=None),
    status_filter: EntityStatus | None = Query(default=None, alias="status"),
    include_archived: bool = Query(default=False),
    ctx: RequestContext = Depends(require(P_HOSTEL_LIST)),
    session: SessionDep = None,
):
    return await service.list_hostels(
        session,
        ctx,
        params,
        search=search,
        status=status_filter.value if status_filter else None,
        include_archived=include_archived,
    )


@router.get("/hostels/{hostel_id}", response_model=HostelRead)
async def get_hostel(
    hostel_id: str,
    ctx: RequestContext = Depends(require(P_HOSTEL_READ)),
    session: SessionDep = None,
):
    return await service.get_hostel(session, ctx, hostel_id)


@router.post("/hostels", response_model=HostelRead, status_code=status.HTTP_201_CREATED)
async def create_hostel(
    data: HostelCreate,
    ctx: RequestContext = Depends(require(P_HOSTEL_CREATE)),
    session: SessionDep = None,
):
    return await service.create_hostel(session, ctx, data)


@router.patch("/hostels/{hostel_id}", response_model=HostelRead)
async def update_hostel(
    hostel_id: str,
    data: HostelUpdate,
    ctx: RequestContext = Depends(require(P_HOSTEL_UPDATE)),
    session: SessionDep = None,
):
    hostel = await service.get_hostel_model(session, ctx, hostel_id)
    updated = await service.update_hostel(session, ctx, hostel, data)
    return await service.get_hostel(session, ctx, updated.id)


@router.post("/hostels/{hostel_id}/archive", response_model=HostelRead)
async def archive_hostel(
    hostel_id: str,
    data: VersionedAction,
    ctx: RequestContext = Depends(require(P_HOSTEL_ARCHIVE)),
    session: SessionDep = None,
):
    hostel = await service.get_hostel_model(session, ctx, hostel_id)
    archived = await service.archive_hostel(session, ctx, hostel, data.version)
    return await service.get_hostel(session, ctx, archived.id)


# --- Rooms ------------------------------------------------------------------
@router.get("/rooms", response_model=CursorPage[RoomRead])
async def list_rooms(
    params: CursorParams = Depends(),
    hostel_id: str | None = Query(default=None),
    search: str | None = Query(default=None),
    include_archived: bool = Query(default=False),
    ctx: RequestContext = Depends(require(P_HOSTEL_ROOM_LIST)),
    session: SessionDep = None,
):
    return await service.list_rooms(
        session, ctx, params, hostel_id=hostel_id, search=search,
        include_archived=include_archived,
    )


@router.get("/rooms/{room_id}", response_model=RoomRead)
async def get_room(
    room_id: str,
    ctx: RequestContext = Depends(require(P_HOSTEL_ROOM_READ)),
    session: SessionDep = None,
):
    return await service.get_room(session, ctx, room_id)


@router.post("/rooms", response_model=RoomRead, status_code=status.HTTP_201_CREATED)
async def create_room(
    data: RoomCreate,
    ctx: RequestContext = Depends(require(P_HOSTEL_ROOM_CREATE)),
    session: SessionDep = None,
):
    return await service.create_room(session, ctx, data)


@router.patch("/rooms/{room_id}", response_model=RoomRead)
async def update_room(
    room_id: str,
    data: RoomUpdate,
    ctx: RequestContext = Depends(require(P_HOSTEL_ROOM_UPDATE)),
    session: SessionDep = None,
):
    room = await service.get_room_model(session, ctx, room_id)
    updated = await service.update_room(session, ctx, room, data)
    return await service.get_room(session, ctx, updated.id)


@router.post("/rooms/{room_id}/archive", response_model=RoomRead)
async def archive_room(
    room_id: str,
    data: VersionedAction,
    ctx: RequestContext = Depends(require(P_HOSTEL_ROOM_ARCHIVE)),
    session: SessionDep = None,
):
    room = await service.get_room_model(session, ctx, room_id)
    return await service.archive_room(session, ctx, room, data.version)


# --- Beds -------------------------------------------------------------------
@router.get("/beds", response_model=CursorPage[BedRead])
async def list_beds(
    params: CursorParams = Depends(),
    room_id: str | None = Query(default=None),
    status_filter: BedStatus | None = Query(default=None, alias="status"),
    include_archived: bool = Query(default=False),
    ctx: RequestContext = Depends(require(P_HOSTEL_BED_LIST)),
    session: SessionDep = None,
):
    return await service.list_beds(
        session,
        ctx,
        params,
        room_id=room_id,
        status=status_filter.value if status_filter else None,
        include_archived=include_archived,
    )


@router.get("/beds/{bed_id}", response_model=BedRead)
async def get_bed(
    bed_id: str,
    ctx: RequestContext = Depends(require(P_HOSTEL_BED_READ)),
    session: SessionDep = None,
):
    return await service.get_bed(session, ctx, bed_id)


@router.post("/beds", response_model=BedRead, status_code=status.HTTP_201_CREATED)
async def create_bed(
    data: BedCreate,
    ctx: RequestContext = Depends(require(P_HOSTEL_BED_CREATE)),
    session: SessionDep = None,
):
    return await service.create_bed(session, ctx, data)


@router.patch("/beds/{bed_id}", response_model=BedRead)
async def update_bed(
    bed_id: str,
    data: BedUpdate,
    ctx: RequestContext = Depends(require(P_HOSTEL_BED_UPDATE)),
    session: SessionDep = None,
):
    bed = await service.get_bed_model(session, ctx, bed_id)
    updated = await service.update_bed(session, ctx, bed, data)
    return await service.get_bed(session, ctx, updated.id)


@router.post("/beds/{bed_id}/archive", response_model=BedRead)
async def archive_bed(
    bed_id: str,
    data: VersionedAction,
    ctx: RequestContext = Depends(require(P_HOSTEL_BED_ARCHIVE)),
    session: SessionDep = None,
):
    bed = await service.get_bed_model(session, ctx, bed_id)
    return await service.archive_bed(session, ctx, bed, data.version)


# --- Allocations ------------------------------------------------------------
@router.get("/allocations", response_model=CursorPage[AllocationRead])
async def list_allocations(
    params: CursorParams = Depends(),
    student_id: str | None = Query(default=None),
    bed_id: str | None = Query(default=None),
    status_filter: AllocationStatus | None = Query(default=None, alias="status"),
    include_history: bool = Query(default=False),
    ctx: RequestContext = Depends(require(P_ALLOCATION_LIST)),
    session: SessionDep = None,
):
    return await service.list_allocations(
        session,
        ctx,
        params,
        student_id=student_id,
        bed_id=bed_id,
        status=status_filter.value if status_filter else None,
        include_history=include_history,
    )


@router.get("/allocations/{allocation_id}", response_model=AllocationRead)
async def get_allocation(
    allocation_id: str,
    ctx: RequestContext = Depends(require(P_ALLOCATION_READ)),
    session: SessionDep = None,
):
    return await service.get_allocation(session, ctx, allocation_id)


@router.post("/allocations", response_model=AllocationRead, status_code=status.HTTP_201_CREATED)
async def create_allocation(
    data: AllocationCreate,
    ctx: RequestContext = Depends(require(P_ALLOCATION_CREATE)),
    session: SessionDep = None,
):
    return await service.create_allocation(session, ctx, data)


@router.post("/allocations/{allocation_id}/transfer", response_model=AllocationRead)
async def transfer_allocation(
    allocation_id: str,
    data: AllocationTransfer,
    ctx: RequestContext = Depends(require(P_ALLOCATION_TRANSFER)),
    session: SessionDep = None,
):
    allocation = await service.get_allocation_model(session, ctx, allocation_id)
    return await service.transfer_allocation(session, ctx, allocation, data)


@router.post("/allocations/{allocation_id}/end", response_model=AllocationRead)
async def end_allocation(
    allocation_id: str,
    data: AllocationEnd,
    ctx: RequestContext = Depends(require(P_ALLOCATION_END)),
    session: SessionDep = None,
):
    allocation = await service.get_allocation_model(session, ctx, allocation_id)
    return await service.end_allocation(session, ctx, allocation, data)
