"""Transport routes and stops, vehicles, route assignments and student assignments."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field

from app.core.authz import require
from app.core.context import RequestContext
from app.core.pagination import CursorPage, CursorParams
from app.db.session import SessionDep
from app.modules.operations.enums import AssignmentStatus, VehicleStatus
from app.modules.operations.permissions import (
    P_ROUTE_ARCHIVE,
    P_ROUTE_ASSIGNMENT_CREATE,
    P_ROUTE_ASSIGNMENT_LIST,
    P_ROUTE_ASSIGNMENT_READ,
    P_ROUTE_ASSIGNMENT_UPDATE,
    P_ROUTE_CREATE,
    P_ROUTE_LIST,
    P_ROUTE_READ,
    P_ROUTE_UPDATE,
    P_STOP_ARCHIVE,
    P_STOP_CREATE,
    P_STOP_LIST,
    P_STOP_READ,
    P_STOP_UPDATE,
    P_STUDENT_ASSIGNMENT_CREATE,
    P_STUDENT_ASSIGNMENT_LIST,
    P_STUDENT_ASSIGNMENT_READ,
    P_STUDENT_ASSIGNMENT_UPDATE,
    P_VEHICLE_ARCHIVE,
    P_VEHICLE_CREATE,
    P_VEHICLE_LIST,
    P_VEHICLE_READ,
    P_VEHICLE_UPDATE,
)
from app.modules.operations.transport import service
from app.modules.operations.transport.schemas import (
    RouteAssignmentCreate,
    RouteAssignmentRead,
    RouteAssignmentUpdate,
    RouteCreate,
    RouteRead,
    RouteUpdate,
    StopCreate,
    StopRead,
    StopUpdate,
    StudentAssignmentCreate,
    StudentAssignmentEnd,
    StudentAssignmentRead,
    StudentAssignmentUpdate,
    VehicleCreate,
    VehicleRead,
    VehicleUpdate,
    VersionedAction,
)

router = APIRouter(prefix="/transport", tags=["operations-transport"])


class RouteAssignmentEnd(BaseModel):
    version: int = Field(ge=1)
    end_date: date


# --- Routes -----------------------------------------------------------------
@router.get("/routes", response_model=CursorPage[RouteRead])
async def list_routes(
    params: CursorParams = Depends(),
    search: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    include_archived: bool = Query(default=False),
    ctx: RequestContext = Depends(require(P_ROUTE_LIST)),
    session: SessionDep = None,
):
    return await service.list_routes(
        session,
        ctx,
        params,
        search=search,
        status=status_filter,
        include_archived=include_archived,
    )


@router.get("/routes/{route_id}", response_model=RouteRead)
async def get_route(
    route_id: str,
    ctx: RequestContext = Depends(require(P_ROUTE_READ)),
    session: SessionDep = None,
):
    return await service.get_route(session, ctx, route_id)


@router.post("/routes", response_model=RouteRead, status_code=status.HTTP_201_CREATED)
async def create_route(
    data: RouteCreate,
    ctx: RequestContext = Depends(require(P_ROUTE_CREATE)),
    session: SessionDep = None,
):
    return await service.create_route(session, ctx, data)


@router.patch("/routes/{route_id}", response_model=RouteRead)
async def update_route(
    route_id: str,
    data: RouteUpdate,
    ctx: RequestContext = Depends(require(P_ROUTE_UPDATE)),
    session: SessionDep = None,
):
    route = await service.get_route(session, ctx, route_id)
    return await service.update_route(session, ctx, route, data)


@router.post("/routes/{route_id}/archive", response_model=RouteRead)
async def archive_route(
    route_id: str,
    data: VersionedAction,
    ctx: RequestContext = Depends(require(P_ROUTE_ARCHIVE)),
    session: SessionDep = None,
):
    route = await service.get_route(session, ctx, route_id)
    return await service.archive_route(session, ctx, route, data.version)


# --- Stops ------------------------------------------------------------------
@router.get("/stops", response_model=CursorPage[StopRead])
async def list_stops(
    params: CursorParams = Depends(),
    route_id: str | None = Query(default=None),
    search: str | None = Query(default=None),
    include_archived: bool = Query(default=False),
    ctx: RequestContext = Depends(require(P_STOP_LIST)),
    session: SessionDep = None,
):
    return await service.list_stops(
        session,
        ctx,
        params,
        route_id=route_id,
        search=search,
        include_archived=include_archived,
    )


@router.get("/stops/{stop_id}", response_model=StopRead)
async def get_stop(
    stop_id: str,
    ctx: RequestContext = Depends(require(P_STOP_READ)),
    session: SessionDep = None,
):
    return await service.get_stop(session, ctx, stop_id)


@router.post("/stops", response_model=StopRead, status_code=status.HTTP_201_CREATED)
async def create_stop(
    data: StopCreate,
    ctx: RequestContext = Depends(require(P_STOP_CREATE)),
    session: SessionDep = None,
):
    return await service.create_stop(session, ctx, data)


@router.patch("/stops/{stop_id}", response_model=StopRead)
async def update_stop(
    stop_id: str,
    data: StopUpdate,
    ctx: RequestContext = Depends(require(P_STOP_UPDATE)),
    session: SessionDep = None,
):
    stop = await service.get_stop_model(session, ctx, stop_id)
    return await service.update_stop(session, ctx, stop, data)


@router.post("/stops/{stop_id}/archive", response_model=StopRead)
async def archive_stop(
    stop_id: str,
    data: VersionedAction,
    ctx: RequestContext = Depends(require(P_STOP_ARCHIVE)),
    session: SessionDep = None,
):
    stop = await service.get_stop_model(session, ctx, stop_id)
    return await service.archive_stop(session, ctx, stop, data.version)


# --- Vehicles ---------------------------------------------------------------
@router.get("/vehicles", response_model=CursorPage[VehicleRead])
async def list_vehicles(
    params: CursorParams = Depends(),
    search: str | None = Query(default=None),
    status_filter: VehicleStatus | None = Query(default=None, alias="status"),
    include_archived: bool = Query(default=False),
    ctx: RequestContext = Depends(require(P_VEHICLE_LIST)),
    session: SessionDep = None,
):
    return await service.list_vehicles(
        session,
        ctx,
        params,
        search=search,
        status=status_filter.value if status_filter else None,
        include_archived=include_archived,
    )


@router.get("/vehicles/{vehicle_id}", response_model=VehicleRead)
async def get_vehicle(
    vehicle_id: str,
    ctx: RequestContext = Depends(require(P_VEHICLE_READ)),
    session: SessionDep = None,
):
    return await service.get_vehicle(session, ctx, vehicle_id)


@router.post("/vehicles", response_model=VehicleRead, status_code=status.HTTP_201_CREATED)
async def create_vehicle(
    data: VehicleCreate,
    ctx: RequestContext = Depends(require(P_VEHICLE_CREATE)),
    session: SessionDep = None,
):
    return await service.create_vehicle(session, ctx, data)


@router.patch("/vehicles/{vehicle_id}", response_model=VehicleRead)
async def update_vehicle(
    vehicle_id: str,
    data: VehicleUpdate,
    ctx: RequestContext = Depends(require(P_VEHICLE_UPDATE)),
    session: SessionDep = None,
):
    vehicle = await service.get_vehicle(session, ctx, vehicle_id)
    return await service.update_vehicle(session, ctx, vehicle, data)


@router.post("/vehicles/{vehicle_id}/archive", response_model=VehicleRead)
async def archive_vehicle(
    vehicle_id: str,
    data: VersionedAction,
    ctx: RequestContext = Depends(require(P_VEHICLE_ARCHIVE)),
    session: SessionDep = None,
):
    vehicle = await service.get_vehicle(session, ctx, vehicle_id)
    return await service.archive_vehicle(session, ctx, vehicle, data.version)


# --- Route assignments ------------------------------------------------------
@router.get("/route-assignments", response_model=CursorPage[RouteAssignmentRead])
async def list_route_assignments(
    params: CursorParams = Depends(),
    route_id: str | None = Query(default=None),
    status_filter: AssignmentStatus | None = Query(default=None, alias="status"),
    ctx: RequestContext = Depends(require(P_ROUTE_ASSIGNMENT_LIST)),
    session: SessionDep = None,
):
    return await service.list_route_assignments(
        session,
        ctx,
        params,
        route_id=route_id,
        status=status_filter.value if status_filter else None,
    )


@router.get("/route-assignments/{assignment_id}", response_model=RouteAssignmentRead)
async def get_route_assignment(
    assignment_id: str,
    ctx: RequestContext = Depends(require(P_ROUTE_ASSIGNMENT_READ)),
    session: SessionDep = None,
):
    return await service.get_route_assignment(session, ctx, assignment_id)


@router.post(
    "/route-assignments",
    response_model=RouteAssignmentRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_route_assignment(
    data: RouteAssignmentCreate,
    ctx: RequestContext = Depends(require(P_ROUTE_ASSIGNMENT_CREATE)),
    session: SessionDep = None,
):
    return await service.create_route_assignment(session, ctx, data)


@router.patch("/route-assignments/{assignment_id}", response_model=RouteAssignmentRead)
async def update_route_assignment(
    assignment_id: str,
    data: RouteAssignmentUpdate,
    ctx: RequestContext = Depends(require(P_ROUTE_ASSIGNMENT_UPDATE)),
    session: SessionDep = None,
):
    assignment = await service.get_route_assignment_model(session, ctx, assignment_id)
    return await service.update_route_assignment(session, ctx, assignment, data)


@router.post("/route-assignments/{assignment_id}/end", response_model=RouteAssignmentRead)
async def end_route_assignment(
    assignment_id: str,
    data: RouteAssignmentEnd,
    ctx: RequestContext = Depends(require(P_ROUTE_ASSIGNMENT_UPDATE)),
    session: SessionDep = None,
):
    assignment = await service.get_route_assignment_model(session, ctx, assignment_id)
    return await service.end_route_assignment(
        session, ctx, assignment, data.version, data.end_date
    )


# --- Student assignments ----------------------------------------------------
@router.get("/student-assignments", response_model=CursorPage[StudentAssignmentRead])
async def list_student_assignments(
    params: CursorParams = Depends(),
    route_id: str | None = Query(default=None),
    student_id: str | None = Query(default=None),
    status_filter: AssignmentStatus | None = Query(default=None, alias="status"),
    include_history: bool = Query(default=False),
    ctx: RequestContext = Depends(require(P_STUDENT_ASSIGNMENT_LIST)),
    session: SessionDep = None,
):
    return await service.list_student_assignments(
        session,
        ctx,
        params,
        route_id=route_id,
        student_id=student_id,
        status=status_filter.value if status_filter else None,
        include_history=include_history,
    )


@router.get("/student-assignments/{assignment_id}", response_model=StudentAssignmentRead)
async def get_student_assignment(
    assignment_id: str,
    ctx: RequestContext = Depends(require(P_STUDENT_ASSIGNMENT_READ)),
    session: SessionDep = None,
):
    return await service.get_student_assignment(session, ctx, assignment_id)


@router.post(
    "/student-assignments",
    response_model=StudentAssignmentRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_student_assignment(
    data: StudentAssignmentCreate,
    ctx: RequestContext = Depends(require(P_STUDENT_ASSIGNMENT_CREATE)),
    session: SessionDep = None,
):
    return await service.create_student_assignment(session, ctx, data)


@router.patch("/student-assignments/{assignment_id}", response_model=StudentAssignmentRead)
async def update_student_assignment(
    assignment_id: str,
    data: StudentAssignmentUpdate,
    ctx: RequestContext = Depends(require(P_STUDENT_ASSIGNMENT_UPDATE)),
    session: SessionDep = None,
):
    assignment = await service.get_student_assignment_model(session, ctx, assignment_id)
    return await service.update_student_assignment(session, ctx, assignment, data)


@router.post("/student-assignments/{assignment_id}/end", response_model=StudentAssignmentRead)
async def end_student_assignment(
    assignment_id: str,
    data: StudentAssignmentEnd,
    ctx: RequestContext = Depends(require(P_STUDENT_ASSIGNMENT_UPDATE)),
    session: SessionDep = None,
):
    assignment = await service.get_student_assignment_model(session, ctx, assignment_id)
    return await service.end_student_assignment(session, ctx, assignment, data)
