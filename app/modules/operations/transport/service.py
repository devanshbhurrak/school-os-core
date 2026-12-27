"""Transport business logic: routes, stops, vehicles, assignments and capacity."""
from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext
from app.core.errors import ConflictError, InvalidRequestError, NotFoundError, StaleResourceError
from app.core.pagination import CursorPage, CursorParams
from app.modules.hr.employees.models import Employee
from app.modules.operations.common import advisory_lock, require_school, snapshot
from app.modules.operations.enums import (
    AssignmentStatus,
    EntityStatus,
    VehicleStatus,
)
from app.modules.operations.transport import repository
from app.modules.operations.transport.models import (
    StudentTransportAssignment,
    TransportRoute,
    TransportRouteAssignment,
    TransportStop,
    Vehicle,
)
from app.modules.operations.transport.schemas import (
    RouteAssignmentCreate,
    RouteAssignmentRead,
    RouteAssignmentUpdate,
    RouteCreate,
    RouteUpdate,
    StopCreate,
    StopRead,
    StopUpdate,
    StudentAssignmentCreate,
    StudentAssignmentEnd,
    StudentAssignmentRead,
    StudentAssignmentUpdate,
    VehicleCreate,
    VehicleUpdate,
)
from app.modules.people.models import Person
from app.modules.platform_.audit.service import audit
from app.modules.students.models import Student

_ROUTE_FIELDS = ["code", "name", "description", "status"]
_STOP_FIELDS = ["route_id", "name", "landmark", "sequence_no", "status"]
_VEHICLE_FIELDS = ["registration_number", "make", "model", "capacity", "status"]
_ROUTE_ASSIGNMENT_FIELDS = [
    "route_id",
    "vehicle_id",
    "driver_employee_id",
    "attendant_employee_id",
    "effective_from",
    "effective_to",
    "status",
]
_STUDENT_ASSIGNMENT_FIELDS = [
    "student_id",
    "route_id",
    "stop_id",
    "effective_from",
    "effective_to",
    "status",
    "ended_reason",
]

_INACTIVE_EMPLOYEE_STATUSES = ("RESIGNED", "TERMINATED", "RETIRED", "INACTIVE")


# ---------------------------------------------------------------------------
# Lookups / validation helpers
# ---------------------------------------------------------------------------
async def _get_route_or_404(session: AsyncSession, school_id: str, route_id: str) -> TransportRoute:
    route = await repository.get_route(session, school_id, route_id)
    if route is None:
        raise NotFoundError("The transport route was not found.", code="TRANSPORT_ROUTE_NOT_FOUND")
    return route


async def _get_vehicle_or_404(session: AsyncSession, school_id: str, vehicle_id: str) -> Vehicle:
    vehicle = await repository.get_vehicle(session, school_id, vehicle_id)
    if vehicle is None:
        raise NotFoundError("The vehicle was not found.", code="VEHICLE_NOT_FOUND")
    return vehicle


async def _validate_employee(
    session: AsyncSession, school_id: str, employee_id: str
) -> Employee:
    stmt = select(Employee).where(
        Employee.id == employee_id,
        Employee.school_id == school_id,
        Employee.deleted_at.is_(None),
    )
    employee = (await session.scalars(stmt)).first()
    if employee is None:
        raise NotFoundError("The employee was not found.", code="EMPLOYEE_NOT_FOUND")
    if employee.archived_at is not None or employee.status in _INACTIVE_EMPLOYEE_STATUSES:
        raise ConflictError(
            "The employee is not active and cannot be assigned to transport.",
            code="EMPLOYEE_INACTIVE",
        )
    return employee


async def _validate_student(session: AsyncSession, school_id: str, student_id: str) -> Student:
    stmt = select(Student).where(
        Student.id == student_id,
        Student.school_id == school_id,
        Student.deleted_at.is_(None),
    )
    student = (await session.scalars(stmt)).first()
    if student is None:
        raise NotFoundError("The student was not found.", code="STUDENT_NOT_FOUND")
    if student.status != "ACTIVE":
        raise ConflictError(
            "Only active students can be assigned to transport.",
            code="STUDENT_NOT_ACTIVE",
        )
    return student


def _check_date_range(start: date, end: date | None) -> None:
    if end is not None and end < start:
        raise InvalidRequestError(
            "The end date cannot be before the start date.",
            code="INVALID_DATE_RANGE",
        )


async def _employee_names(
    session: AsyncSession, school_id: str, ids: set[str]
) -> dict[str, str]:
    if not ids:
        return {}
    stmt = (
        select(Employee.id, Person.first_name, Person.last_name)
        .join(Person, Employee.person_id == Person.id)
        .where(Employee.school_id == school_id, Employee.id.in_(ids))
    )
    rows = (await session.execute(stmt)).all()
    return {emp_id: f"{first} {last}".strip() for emp_id, first, last in rows}


async def _route_names(session: AsyncSession, school_id: str, ids: set[str]) -> dict[str, str]:
    if not ids:
        return {}
    rows = (
        await session.execute(
            select(TransportRoute.id, TransportRoute.name).where(
                TransportRoute.school_id == school_id, TransportRoute.id.in_(ids)
            )
        )
    ).all()
    return {rid: name for rid, name in rows}


async def _stop_names(session: AsyncSession, school_id: str, ids: set[str]) -> dict[str, str]:
    if not ids:
        return {}
    rows = (
        await session.execute(
            select(TransportStop.id, TransportStop.name).where(
                TransportStop.school_id == school_id, TransportStop.id.in_(ids)
            )
        )
    ).all()
    return {sid: name for sid, name in rows}


async def _student_names(
    session: AsyncSession, school_id: str, ids: set[str]
) -> dict[str, tuple[str, str]]:
    if not ids:
        return {}
    stmt = (
        select(Student.id, Student.admission_number, Person.first_name, Person.last_name)
        .join(Person, Student.person_id == Person.id)
        .where(Student.school_id == school_id, Student.id.in_(ids))
    )
    rows = (await session.execute(stmt)).all()
    return {
        sid: (f"{first} {last}".strip(), admission)
        for sid, admission, first, last in rows
    }


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
async def list_routes(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    search: str | None = None,
    status: str | None = None,
    include_archived: bool = False,
) -> CursorPage[TransportRoute]:
    school_id = require_school(ctx)
    return await repository.list_routes(
        session,
        school_id,
        params,
        search=search,
        status=status,
        include_archived=include_archived,
    )


async def get_route(session: AsyncSession, ctx: RequestContext, route_id: str) -> TransportRoute:
    return await _get_route_or_404(session, require_school(ctx), route_id)


async def create_route(
    session: AsyncSession, ctx: RequestContext, data: RouteCreate
) -> TransportRoute:
    school_id = require_school(ctx)
    if await repository.get_route_by_code(session, school_id, data.code):
        raise ConflictError(
            "A transport route with this code already exists.",
            code="TRANSPORT_ROUTE_CODE_TAKEN",
            details={"code": data.code},
        )
    route = TransportRoute(
        school_id=school_id,
        organization_id=ctx.organization_id,
        code=data.code.strip(),
        name=data.name.strip(),
        description=data.description,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(route)
    await session.flush()
    await audit(
        session,
        ctx,
        action="TRANSPORT_ROUTE_CREATED",
        entity_type="transport_route",
        entity_id=route.id,
        summary=f"Transport route {route.code} created",
        after=snapshot(route, _ROUTE_FIELDS),
    )
    return route


async def update_route(
    session: AsyncSession, ctx: RequestContext, route: TransportRoute, data: RouteUpdate
) -> TransportRoute:
    if route.version != data.version:
        raise StaleResourceError()
    if route.archived_at is not None or route.status == EntityStatus.ARCHIVED.value:
        raise ConflictError("This route is archived and cannot be modified.", code="ROUTE_ARCHIVED")
    payload = data.model_dump(exclude_unset=True, exclude={"version"})
    if payload.get("code"):
        payload["code"] = payload["code"].strip()
        other = await repository.get_route_by_code(session, route.school_id, payload["code"])
        if other is not None and other.id != route.id:
            raise ConflictError(
                "A transport route with this code already exists.",
                code="TRANSPORT_ROUTE_CODE_TAKEN",
                details={"code": payload["code"]},
            )
    if payload.get("name"):
        payload["name"] = payload["name"].strip()
    before = snapshot(route, _ROUTE_FIELDS)
    for field, value in payload.items():
        setattr(route, field, value)
    route.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="TRANSPORT_ROUTE_UPDATED",
        entity_type="transport_route",
        entity_id=route.id,
        summary=f"Transport route {route.code} updated",
        before=before,
        after=snapshot(route, _ROUTE_FIELDS),
    )
    return route


async def archive_route(
    session: AsyncSession, ctx: RequestContext, route: TransportRoute, version: int
) -> TransportRoute:
    if route.version != version:
        raise StaleResourceError()
    if route.archived_at is not None:
        raise ConflictError("This route is already archived.", code="ROUTE_ALREADY_ARCHIVED")
    active = await repository.find_active_route_assignment(session, route.school_id, route.id)
    if active is not None:
        raise ConflictError(
            "End the active route assignment before archiving this route.",
            code="ROUTE_HAS_ACTIVE_ASSIGNMENT",
        )
    before = snapshot(route, _ROUTE_FIELDS)
    route.status = EntityStatus.ARCHIVED.value
    route.archived_at = datetime.now(UTC)
    route.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="TRANSPORT_ROUTE_ARCHIVED",
        entity_type="transport_route",
        entity_id=route.id,
        summary=f"Transport route {route.code} archived",
        before=before,
        after=snapshot(route, _ROUTE_FIELDS),
    )
    return route


# ---------------------------------------------------------------------------
# Stops
# ---------------------------------------------------------------------------
async def _present_stop(session: AsyncSession, stop: TransportStop) -> StopRead:
    names = await _route_names(session, stop.school_id, {stop.route_id})
    data = StopRead.model_validate(stop)
    return data.model_copy(update={"route_name": names.get(stop.route_id)})


async def list_stops(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    route_id: str | None = None,
    search: str | None = None,
    include_archived: bool = False,
) -> CursorPage[StopRead]:
    school_id = require_school(ctx)
    page = await repository.list_stops(
        session,
        school_id,
        params,
        route_id=route_id,
        search=search,
        include_archived=include_archived,
    )
    names = await _route_names(session, school_id, {s.route_id for s in page.items})
    items = [
        StopRead.model_validate(s).model_copy(update={"route_name": names.get(s.route_id)})
        for s in page.items
    ]
    return CursorPage[StopRead](
        items=items, next_cursor=page.next_cursor, has_more=page.has_more
    )


async def get_stop_model(
    session: AsyncSession, ctx: RequestContext, stop_id: str
) -> TransportStop:
    school_id = require_school(ctx)
    stop = await repository.get_stop(session, school_id, stop_id)
    if stop is None:
        raise NotFoundError("The route stop was not found.", code="TRANSPORT_STOP_NOT_FOUND")
    return stop


async def get_stop(session: AsyncSession, ctx: RequestContext, stop_id: str) -> StopRead:
    return await _present_stop(session, await get_stop_model(session, ctx, stop_id))


async def create_stop(session: AsyncSession, ctx: RequestContext, data: StopCreate) -> StopRead:
    school_id = require_school(ctx)
    route = await _get_route_or_404(session, school_id, data.route_id)
    if route.status != EntityStatus.ACTIVE.value or route.archived_at is not None:
        raise ConflictError(
            "Stops can only be added to an active route.", code="TRANSPORT_ROUTE_NOT_ACTIVE"
        )
    if await repository.get_stop_by_sequence(session, school_id, route.id, data.sequence_no):
        raise ConflictError(
            "Another stop already uses this sequence number on this route.",
            code="TRANSPORT_STOP_SEQUENCE_TAKEN",
        )
    if await repository.get_stop_by_name(session, school_id, route.id, data.name):
        raise ConflictError(
            "Another stop with this name already exists on this route.",
            code="TRANSPORT_STOP_NAME_TAKEN",
        )
    stop = TransportStop(
        school_id=school_id,
        organization_id=ctx.organization_id,
        route_id=route.id,
        name=data.name.strip(),
        landmark=data.landmark,
        sequence_no=data.sequence_no,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(stop)
    await session.flush()
    await audit(
        session,
        ctx,
        action="TRANSPORT_STOP_CREATED",
        entity_type="transport_stop",
        entity_id=stop.id,
        summary=f"Stop {stop.name} added to route {route.code}",
        after=snapshot(stop, _STOP_FIELDS),
    )
    return await _present_stop(session, stop)


async def update_stop(
    session: AsyncSession, ctx: RequestContext, stop: TransportStop, data: StopUpdate
) -> StopRead:
    if stop.version != data.version:
        raise StaleResourceError()
    if stop.archived_at is not None or stop.status == EntityStatus.ARCHIVED.value:
        raise ConflictError("This stop is archived and cannot be modified.", code="STOP_ARCHIVED")
    payload = data.model_dump(exclude_unset=True, exclude={"version"})
    if payload.get("name") is not None:
        payload["name"] = payload["name"].strip()
        other = await repository.get_stop_by_name(
            session, stop.school_id, stop.route_id, payload["name"], exclude_id=stop.id
        )
        if other is not None:
            raise ConflictError(
                "Another stop with this name already exists on this route.",
                code="TRANSPORT_STOP_NAME_TAKEN",
            )
    if payload.get("sequence_no") is not None:
        other = await repository.get_stop_by_sequence(
            session,
            stop.school_id,
            stop.route_id,
            payload["sequence_no"],
            exclude_id=stop.id,
        )
        if other is not None:
            raise ConflictError(
                "Another stop already uses this sequence number on this route.",
                code="TRANSPORT_STOP_SEQUENCE_TAKEN",
            )
    before = snapshot(stop, _STOP_FIELDS)
    for field, value in payload.items():
        setattr(stop, field, value)
    stop.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="TRANSPORT_STOP_UPDATED",
        entity_type="transport_stop",
        entity_id=stop.id,
        summary=f"Stop {stop.name} updated",
        before=before,
        after=snapshot(stop, _STOP_FIELDS),
    )
    return await _present_stop(session, stop)


async def archive_stop(
    session: AsyncSession, ctx: RequestContext, stop: TransportStop, version: int
) -> StopRead:
    if stop.version != version:
        raise StaleResourceError()
    if stop.archived_at is not None:
        raise ConflictError("This stop is already archived.", code="STOP_ALREADY_ARCHIVED")
    before = snapshot(stop, _STOP_FIELDS)
    stop.status = EntityStatus.ARCHIVED.value
    stop.archived_at = datetime.now(UTC)
    stop.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="TRANSPORT_STOP_ARCHIVED",
        entity_type="transport_stop",
        entity_id=stop.id,
        summary=f"Stop {stop.name} archived",
        before=before,
        after=snapshot(stop, _STOP_FIELDS),
    )
    return await _present_stop(session, stop)


# ---------------------------------------------------------------------------
# Vehicles
# ---------------------------------------------------------------------------
async def list_vehicles(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    search: str | None = None,
    status: str | None = None,
    include_archived: bool = False,
) -> CursorPage[Vehicle]:
    school_id = require_school(ctx)
    return await repository.list_vehicles(
        session,
        school_id,
        params,
        search=search,
        status=status,
        include_archived=include_archived,
    )


async def get_vehicle(session: AsyncSession, ctx: RequestContext, vehicle_id: str) -> Vehicle:
    return await _get_vehicle_or_404(session, require_school(ctx), vehicle_id)


async def create_vehicle(
    session: AsyncSession, ctx: RequestContext, data: VehicleCreate
) -> Vehicle:
    school_id = require_school(ctx)
    if await repository.get_vehicle_by_registration(
        session, school_id, data.registration_number
    ):
        raise ConflictError(
            "A vehicle with this registration number already exists.",
            code="VEHICLE_REGISTRATION_TAKEN",
            details={"registration_number": data.registration_number},
        )
    vehicle = Vehicle(
        school_id=school_id,
        organization_id=ctx.organization_id,
        registration_number=data.registration_number.strip().upper(),
        make=data.make,
        model=data.model,
        capacity=data.capacity,
        status=data.status.value,
        notes=data.notes,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(vehicle)
    await session.flush()
    await audit(
        session,
        ctx,
        action="TRANSPORT_VEHICLE_CREATED",
        entity_type="vehicle",
        entity_id=vehicle.id,
        summary=f"Vehicle {vehicle.registration_number} created",
        after=snapshot(vehicle, _VEHICLE_FIELDS),
    )
    return vehicle


async def update_vehicle(
    session: AsyncSession, ctx: RequestContext, vehicle: Vehicle, data: VehicleUpdate
) -> Vehicle:
    if vehicle.version != data.version:
        raise StaleResourceError()
    if vehicle.archived_at is not None:
        raise ConflictError(
            "This vehicle is archived and cannot be modified.", code="VEHICLE_ARCHIVED"
        )
    payload = data.model_dump(exclude_unset=True, exclude={"version"})
    if payload.get("registration_number"):
        payload["registration_number"] = payload["registration_number"].strip().upper()
        other = await repository.get_vehicle_by_registration(
            session, vehicle.school_id, payload["registration_number"]
        )
        if other is not None and other.id != vehicle.id:
            raise ConflictError(
                "A vehicle with this registration number already exists.",
                code="VEHICLE_REGISTRATION_TAKEN",
            )
    if payload.get("status") is not None:
        payload["status"] = payload["status"].value
    before = snapshot(vehicle, _VEHICLE_FIELDS)
    for field, value in payload.items():
        setattr(vehicle, field, value)
    vehicle.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="TRANSPORT_VEHICLE_UPDATED",
        entity_type="vehicle",
        entity_id=vehicle.id,
        summary=f"Vehicle {vehicle.registration_number} updated",
        before=before,
        after=snapshot(vehicle, _VEHICLE_FIELDS),
    )
    return vehicle


async def archive_vehicle(
    session: AsyncSession, ctx: RequestContext, vehicle: Vehicle, version: int
) -> Vehicle:
    if vehicle.version != version:
        raise StaleResourceError()
    if vehicle.archived_at is not None:
        raise ConflictError("This vehicle is already archived.", code="VEHICLE_ALREADY_ARCHIVED")
    active = await repository.find_active_vehicle_assignment(session, vehicle.school_id, vehicle.id)
    if active is not None:
        raise ConflictError(
            "End the active route assignment before archiving this vehicle.",
            code="VEHICLE_HAS_ACTIVE_ASSIGNMENT",
        )
    before = snapshot(vehicle, _VEHICLE_FIELDS)
    vehicle.archived_at = datetime.now(UTC)
    vehicle.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="TRANSPORT_VEHICLE_ARCHIVED",
        entity_type="vehicle",
        entity_id=vehicle.id,
        summary=f"Vehicle {vehicle.registration_number} archived",
        before=before,
        after=snapshot(vehicle, _VEHICLE_FIELDS),
    )
    return vehicle


# ---------------------------------------------------------------------------
# Route assignments
# ---------------------------------------------------------------------------
async def _present_route_assignment(
    session: AsyncSession, assignment: TransportRouteAssignment
) -> RouteAssignmentRead:
    route_names = await _route_names(session, assignment.school_id, {assignment.route_id})
    vehicle = await repository.get_vehicle(session, assignment.school_id, assignment.vehicle_id)
    staff_ids = {
        eid
        for eid in (assignment.driver_employee_id, assignment.attendant_employee_id)
        if eid
    }
    names = await _employee_names(session, assignment.school_id, staff_ids)
    return RouteAssignmentRead.model_validate(assignment).model_copy(
        update={
            "route_name": route_names.get(assignment.route_id),
            "vehicle_registration": vehicle.registration_number if vehicle else None,
            "vehicle_capacity": vehicle.capacity if vehicle else None,
            "driver_name": names.get(assignment.driver_employee_id)
            if assignment.driver_employee_id
            else None,
            "attendant_name": names.get(assignment.attendant_employee_id)
            if assignment.attendant_employee_id
            else None,
        }
    )


async def list_route_assignments(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    route_id: str | None = None,
    status: str | None = None,
) -> CursorPage[RouteAssignmentRead]:
    school_id = require_school(ctx)
    page = await repository.list_route_assignments(
        session, school_id, params, route_id=route_id, status=status
    )
    route_names = await _route_names(session, school_id, {a.route_id for a in page.items})
    vehicle_ids = {a.vehicle_id for a in page.items}
    vehicles: dict[str, Vehicle] = {}
    if vehicle_ids:
        rows = (
            await session.scalars(
                select(Vehicle).where(
                    Vehicle.school_id == school_id, Vehicle.id.in_(vehicle_ids)
                )
            )
        ).all()
        vehicles = {v.id: v for v in rows}
    staff_ids = {
        eid
        for a in page.items
        for eid in (a.driver_employee_id, a.attendant_employee_id)
        if eid
    }
    names = await _employee_names(session, school_id, staff_ids)
    items = []
    for a in page.items:
        v = vehicles.get(a.vehicle_id)
        items.append(
            RouteAssignmentRead.model_validate(a).model_copy(
                update={
                    "route_name": route_names.get(a.route_id),
                    "vehicle_registration": v.registration_number if v else None,
                    "vehicle_capacity": v.capacity if v else None,
                    "driver_name": names.get(a.driver_employee_id)
                    if a.driver_employee_id
                    else None,
                    "attendant_name": names.get(a.attendant_employee_id)
                    if a.attendant_employee_id
                    else None,
                }
            )
        )
    return CursorPage[RouteAssignmentRead](
        items=items, next_cursor=page.next_cursor, has_more=page.has_more
    )


async def get_route_assignment_model(
    session: AsyncSession, ctx: RequestContext, assignment_id: str
) -> TransportRouteAssignment:
    school_id = require_school(ctx)
    assignment = await repository.get_route_assignment(session, school_id, assignment_id)
    if assignment is None:
        raise NotFoundError(
            "The route assignment was not found.", code="ROUTE_ASSIGNMENT_NOT_FOUND"
        )
    return assignment


async def get_route_assignment(
    session: AsyncSession, ctx: RequestContext, assignment_id: str
) -> RouteAssignmentRead:
    return await _present_route_assignment(
        session, await get_route_assignment_model(session, ctx, assignment_id)
    )


async def _validate_route_assignment_targets(
    session: AsyncSession,
    school_id: str,
    *,
    route_id: str,
    vehicle_id: str,
    driver_employee_id: str | None,
    attendant_employee_id: str | None,
    exclude_id: str | None = None,
) -> None:
    route = await _get_route_or_404(session, school_id, route_id)
    if route.status != EntityStatus.ACTIVE.value or route.archived_at is not None:
        raise ConflictError("The route is not active.", code="TRANSPORT_ROUTE_NOT_ACTIVE")
    vehicle = await _get_vehicle_or_404(session, school_id, vehicle_id)
    if vehicle.archived_at is not None:
        raise ConflictError("The vehicle is archived.", code="VEHICLE_ARCHIVED")
    if vehicle.status != VehicleStatus.ACTIVE.value:
        raise ConflictError(
            "Only an active vehicle can be assigned to a route.", code="VEHICLE_NOT_ACTIVE"
        )
    if (
        driver_employee_id is not None
        and attendant_employee_id is not None
        and driver_employee_id == attendant_employee_id
    ):
        raise InvalidRequestError(
            "The driver and attendant must be different employees.",
            code="TRANSPORT_STAFF_SAME_EMPLOYEE",
        )
    for employee_id in (driver_employee_id, attendant_employee_id):
        if employee_id is not None:
            await _validate_employee(session, school_id, employee_id)
    if await repository.find_active_route_assignment(
        session, school_id, route_id, exclude_id=exclude_id
    ):
        raise ConflictError(
            "This route already has an active vehicle assignment.",
            code="ROUTE_ALREADY_ASSIGNED",
        )
    if await repository.find_active_vehicle_assignment(
        session, school_id, vehicle_id, exclude_id=exclude_id
    ):
        raise ConflictError(
            "This vehicle is already assigned to another route.",
            code="VEHICLE_ALREADY_ASSIGNED",
        )
    for employee_id in (driver_employee_id, attendant_employee_id):
        if employee_id is not None and await repository.find_active_staff_assignment(
            session, school_id, employee_id, exclude_id=exclude_id
        ):
            raise ConflictError(
                "This employee is already assigned to another active route.",
                code="TRANSPORT_STAFF_ALREADY_ASSIGNED",
            )


async def create_route_assignment(
    session: AsyncSession, ctx: RequestContext, data: RouteAssignmentCreate
) -> RouteAssignmentRead:
    school_id = require_school(ctx)
    _check_date_range(data.effective_from, data.effective_to)
    await advisory_lock(session, f"transport-route-assignment:{school_id}:{data.route_id}")
    await advisory_lock(session, f"transport-vehicle-assignment:{school_id}:{data.vehicle_id}")
    await _validate_route_assignment_targets(
        session,
        school_id,
        route_id=data.route_id,
        vehicle_id=data.vehicle_id,
        driver_employee_id=data.driver_employee_id,
        attendant_employee_id=data.attendant_employee_id,
    )
    assignment = TransportRouteAssignment(
        school_id=school_id,
        organization_id=ctx.organization_id,
        route_id=data.route_id,
        vehicle_id=data.vehicle_id,
        driver_employee_id=data.driver_employee_id,
        attendant_employee_id=data.attendant_employee_id,
        effective_from=data.effective_from,
        effective_to=data.effective_to,
        notes=data.notes,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(assignment)
    await session.flush()
    await audit(
        session,
        ctx,
        action="TRANSPORT_ROUTE_ASSIGNMENT_CREATED",
        entity_type="transport_route_assignment",
        entity_id=assignment.id,
        summary="Vehicle assigned to transport route",
        after=snapshot(assignment, _ROUTE_ASSIGNMENT_FIELDS),
    )
    return await _present_route_assignment(session, assignment)


async def update_route_assignment(
    session: AsyncSession,
    ctx: RequestContext,
    assignment: TransportRouteAssignment,
    data: RouteAssignmentUpdate,
) -> RouteAssignmentRead:
    if assignment.version != data.version:
        raise StaleResourceError()
    if assignment.status != AssignmentStatus.ACTIVE.value:
        raise ConflictError(
            "An ended route assignment cannot be modified.", code="ROUTE_ASSIGNMENT_ENDED"
        )
    school_id = assignment.school_id
    payload = data.model_dump(exclude_unset=True, exclude={"version"})
    route_id = payload.get("route_id", assignment.route_id)
    vehicle_id = payload.get("vehicle_id", assignment.vehicle_id)
    driver_id = payload.get(
        "driver_employee_id", assignment.driver_employee_id
    )
    attendant_id = payload.get(
        "attendant_employee_id", assignment.attendant_employee_id
    )
    start = payload.get("effective_from", assignment.effective_from)
    end = payload.get("effective_to", assignment.effective_to)
    _check_date_range(start, end)
    await advisory_lock(session, f"transport-route-assignment:{school_id}:{route_id}")
    await advisory_lock(session, f"transport-vehicle-assignment:{school_id}:{vehicle_id}")
    await _validate_route_assignment_targets(
        session,
        school_id,
        route_id=route_id,
        vehicle_id=vehicle_id,
        driver_employee_id=driver_id,
        attendant_employee_id=attendant_id,
        exclude_id=assignment.id,
    )
    before = snapshot(assignment, _ROUTE_ASSIGNMENT_FIELDS)
    for field, value in payload.items():
        setattr(assignment, field, value)
    assignment.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="TRANSPORT_ROUTE_ASSIGNMENT_UPDATED",
        entity_type="transport_route_assignment",
        entity_id=assignment.id,
        summary="Route assignment updated",
        before=before,
        after=snapshot(assignment, _ROUTE_ASSIGNMENT_FIELDS),
    )
    return await _present_route_assignment(session, assignment)


async def end_route_assignment(
    session: AsyncSession,
    ctx: RequestContext,
    assignment: TransportRouteAssignment,
    version: int,
    end_date: date,
) -> RouteAssignmentRead:
    if assignment.version != version:
        raise StaleResourceError()
    if assignment.status != AssignmentStatus.ACTIVE.value:
        raise ConflictError(
            "This route assignment is already ended.", code="ROUTE_ASSIGNMENT_ALREADY_ENDED"
        )
    _check_date_range(assignment.effective_from, end_date)
    before = snapshot(assignment, _ROUTE_ASSIGNMENT_FIELDS)
    assignment.effective_to = end_date
    assignment.status = AssignmentStatus.ENDED.value
    assignment.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="TRANSPORT_ROUTE_ASSIGNMENT_ENDED",
        entity_type="transport_route_assignment",
        entity_id=assignment.id,
        summary="Route assignment ended",
        before=before,
        after=snapshot(assignment, _ROUTE_ASSIGNMENT_FIELDS),
    )
    return await _present_route_assignment(session, assignment)


# ---------------------------------------------------------------------------
# Student transport assignments
# ---------------------------------------------------------------------------
async def _present_student_assignment(
    session: AsyncSession, assignment: StudentTransportAssignment
) -> StudentAssignmentRead:
    route_names = await _route_names(session, assignment.school_id, {assignment.route_id})
    stop_ids = {assignment.stop_id} if assignment.stop_id else set()
    stop_names = await _stop_names(session, assignment.school_id, stop_ids)
    students = await _student_names(session, assignment.school_id, {assignment.student_id})
    name, admission = students.get(assignment.student_id, (None, None))
    return StudentAssignmentRead.model_validate(assignment).model_copy(
        update={
            "student_name": name,
            "admission_number": admission,
            "route_name": route_names.get(assignment.route_id),
            "stop_name": stop_names.get(assignment.stop_id)
            if assignment.stop_id
            else None,
        }
    )


async def list_student_assignments(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    route_id: str | None = None,
    student_id: str | None = None,
    status: str | None = None,
    include_history: bool = False,
) -> CursorPage[StudentAssignmentRead]:
    school_id = require_school(ctx)
    page = await repository.list_student_assignments(
        session,
        school_id,
        params,
        route_id=route_id,
        student_id=student_id,
        status=status,
        include_history=include_history,
    )
    route_names = await _route_names(session, school_id, {a.route_id for a in page.items})
    stop_names = await _stop_names(
        session, school_id, {a.stop_id for a in page.items if a.stop_id}
    )
    student_ids = {a.student_id for a in page.items}
    stmt = (
        select(Student.id, Student.admission_number, Person.first_name, Person.last_name)
        .join(Person, Student.person_id == Person.id)
        .where(Student.school_id == school_id, Student.id.in_(student_ids))
        if student_ids
        else None
    )
    student_map: dict[str, tuple[str, str]] = {}
    if stmt is not None:
        for sid, admission, first, last in (await session.execute(stmt)).all():
            student_map[sid] = (f"{first} {last}".strip(), admission)
    items = []
    for a in page.items:
        name, admission = student_map.get(a.student_id, (None, None))
        items.append(
            StudentAssignmentRead.model_validate(a).model_copy(
                update={
                    "student_name": name,
                    "admission_number": admission,
                    "route_name": route_names.get(a.route_id),
                    "stop_name": stop_names.get(a.stop_id) if a.stop_id else None,
                }
            )
        )
    return CursorPage[StudentAssignmentRead](
        items=items, next_cursor=page.next_cursor, has_more=page.has_more
    )


async def get_student_assignment_model(
    session: AsyncSession, ctx: RequestContext, assignment_id: str
) -> StudentTransportAssignment:
    school_id = require_school(ctx)
    assignment = await repository.get_student_assignment(session, school_id, assignment_id)
    if assignment is None:
        raise NotFoundError(
            "The student transport assignment was not found.",
            code="STUDENT_TRANSPORT_ASSIGNMENT_NOT_FOUND",
        )
    return assignment


async def get_student_assignment(
    session: AsyncSession, ctx: RequestContext, assignment_id: str
) -> StudentAssignmentRead:
    return await _present_student_assignment(
        session, await get_student_assignment_model(session, ctx, assignment_id)
    )


async def _validate_route_and_stop(
    session: AsyncSession, school_id: str, route_id: str, stop_id: str | None
) -> TransportRoute:
    route = await _get_route_or_404(session, school_id, route_id)
    if route.status != EntityStatus.ACTIVE.value or route.archived_at is not None:
        raise ConflictError("The route is not active.", code="TRANSPORT_ROUTE_NOT_ACTIVE")
    if stop_id is not None:
        stop = await repository.get_stop(session, school_id, stop_id)
        if stop is None:
            raise NotFoundError("The stop was not found.", code="TRANSPORT_STOP_NOT_FOUND")
        if stop.route_id != route_id:
            raise InvalidRequestError(
                "The selected stop does not belong to the selected route.",
                code="TRANSPORT_STOP_ROUTE_MISMATCH",
            )
        if stop.archived_at is not None or stop.status == EntityStatus.ARCHIVED.value:
            raise ConflictError("The stop is archived.", code="STOP_ARCHIVED")
    return route


async def _validate_route_capacity(
    session: AsyncSession,
    school_id: str,
    route_id: str,
    *,
    exclude_assignment_id: str | None = None,
) -> None:
    route_assignment = await repository.find_active_route_assignment(
        session, school_id, route_id
    )
    if route_assignment is None:
        raise ConflictError(
            "Assign an active vehicle to this route before assigning students.",
            code="TRANSPORT_NO_ACTIVE_VEHICLE",
        )
    vehicle = await repository.get_vehicle(session, school_id, route_assignment.vehicle_id)
    if vehicle is None:
        raise ConflictError(
            "The assigned vehicle was not found.", code="TRANSPORT_NO_ACTIVE_VEHICLE"
        )
    count = await repository.count_active_route_students(
        session, school_id, route_id, exclude_id=exclude_assignment_id
    )
    if count >= vehicle.capacity:
        raise ConflictError(
            "The route vehicle is at full capacity.",
            code="TRANSPORT_ROUTE_CAPACITY_FULL",
            details={"capacity": vehicle.capacity, "assigned": count},
        )


async def create_student_assignment(
    session: AsyncSession, ctx: RequestContext, data: StudentAssignmentCreate
) -> StudentAssignmentRead:
    school_id = require_school(ctx)
    _check_date_range(data.effective_from, data.effective_to)
    await _validate_student(session, school_id, data.student_id)
    await _validate_route_and_stop(session, school_id, data.route_id, data.stop_id)
    await advisory_lock(session, f"transport-student:{school_id}:{data.student_id}")
    await advisory_lock(session, f"transport-route-capacity:{school_id}:{data.route_id}")
    if await repository.find_active_student_assignment(session, school_id, data.student_id):
        raise ConflictError(
            "This student already has an active transport assignment.",
            code="STUDENT_TRANSPORT_ALREADY_ASSIGNED",
        )
    await _validate_route_capacity(session, school_id, data.route_id)
    assignment = StudentTransportAssignment(
        school_id=school_id,
        organization_id=ctx.organization_id,
        student_id=data.student_id,
        route_id=data.route_id,
        stop_id=data.stop_id,
        effective_from=data.effective_from,
        effective_to=data.effective_to,
        notes=data.notes,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(assignment)
    await session.flush()
    await audit(
        session,
        ctx,
        action="TRANSPORT_STUDENT_ASSIGNMENT_CREATED",
        entity_type="student_transport_assignment",
        entity_id=assignment.id,
        summary="Student assigned to school transport",
        after=snapshot(assignment, _STUDENT_ASSIGNMENT_FIELDS),
    )
    return await _present_student_assignment(session, assignment)


async def update_student_assignment(
    session: AsyncSession,
    ctx: RequestContext,
    assignment: StudentTransportAssignment,
    data: StudentAssignmentUpdate,
) -> StudentAssignmentRead:
    if assignment.version != data.version:
        raise StaleResourceError()
    if assignment.status != AssignmentStatus.ACTIVE.value:
        raise ConflictError(
            "An ended transport assignment cannot be modified.",
            code="STUDENT_TRANSPORT_ASSIGNMENT_ENDED",
        )
    school_id = assignment.school_id
    payload = data.model_dump(exclude_unset=True, exclude={"version"})
    route_id = payload.get("route_id", assignment.route_id)
    stop_id = payload.get("stop_id", assignment.stop_id)
    start = payload.get("effective_from", assignment.effective_from)
    end = payload.get("effective_to", assignment.effective_to)
    _check_date_range(start, end)
    await _validate_route_and_stop(session, school_id, route_id, stop_id)
    await advisory_lock(session, f"transport-student:{school_id}:{assignment.student_id}")
    await advisory_lock(session, f"transport-route-capacity:{school_id}:{route_id}")
    if route_id != assignment.route_id:
        await _validate_route_capacity(
            session, school_id, route_id, exclude_assignment_id=assignment.id
        )
    before = snapshot(assignment, _STUDENT_ASSIGNMENT_FIELDS)
    for field, value in payload.items():
        setattr(assignment, field, value)
    assignment.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="TRANSPORT_STUDENT_ASSIGNMENT_UPDATED",
        entity_type="student_transport_assignment",
        entity_id=assignment.id,
        summary="Student transport assignment updated",
        before=before,
        after=snapshot(assignment, _STUDENT_ASSIGNMENT_FIELDS),
    )
    return await _present_student_assignment(session, assignment)


async def end_student_assignment(
    session: AsyncSession,
    ctx: RequestContext,
    assignment: StudentTransportAssignment,
    data: StudentAssignmentEnd,
) -> StudentAssignmentRead:
    if assignment.version != data.version:
        raise StaleResourceError()
    if assignment.status != AssignmentStatus.ACTIVE.value:
        raise ConflictError(
            "This transport assignment is already ended.",
            code="STUDENT_TRANSPORT_ASSIGNMENT_ALREADY_ENDED",
        )
    _check_date_range(assignment.effective_from, data.end_date)
    before = snapshot(assignment, _STUDENT_ASSIGNMENT_FIELDS)
    assignment.effective_to = data.end_date
    assignment.status = AssignmentStatus.ENDED.value
    assignment.ended_reason = data.reason
    assignment.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="TRANSPORT_STUDENT_ASSIGNMENT_ENDED",
        entity_type="student_transport_assignment",
        entity_id=assignment.id,
        summary="Student transport assignment ended",
        before=before,
        after=snapshot(assignment, _STUDENT_ASSIGNMENT_FIELDS),
    )
    return await _present_student_assignment(session, assignment)
