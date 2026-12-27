"""HR employee, department, designation and assignment business logic."""
from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext
from app.core.errors import (
    ConflictError,
    ForbiddenError,
    InvalidRequestError,
    NotFoundError,
    StaleResourceError,
)
from app.core.pagination import CursorPage, CursorParams
from app.modules.hr.common import advisory_lock, school_local_today
from app.modules.hr.employees import repository
from app.modules.hr.employees.models import (
    Department,
    Designation,
    Employee,
    EmployeeAssignment,
)
from app.modules.hr.employees.schemas import (
    AssignmentCreate,
    AssignmentRead,
    AssignmentUpdate,
    DepartmentCreate,
    DepartmentUpdate,
    DesignationCreate,
    DesignationUpdate,
    EmployeeCreate,
    EmployeeRead,
    EmployeeUpdate,
)
from app.modules.hr.enums import (
    EmployeeAssignmentStatus,
    EntityStatus,
)
from app.modules.hr.permissions import P_EMPLOYEE_SENSITIVE_READ
from app.modules.people.models import Person
from app.modules.platform_.audit.service import audit

_EMPLOYEE_AUDIT_FIELDS = [
    "employee_code",
    "employment_type",
    "status",
    "joining_date",
    "employment_start_date",
    "employment_end_date",
]
_ASSIGNMENT_AUDIT_FIELDS = [
    "department_id",
    "designation_id",
    "reporting_manager_id",
    "start_date",
    "end_date",
    "status",
]


def _require_school(ctx: RequestContext) -> str:
    if ctx.school_id is None:
        raise ForbiddenError("No school context is set for this request.")
    if ctx.is_platform_admin:
        raise ForbiddenError(
            "Platform administrators cannot access school HR records directly.",
            code="PLATFORM_HR_AGGREGATE_ONLY",
        )
    return ctx.school_id


def _snapshot(obj: object, fields: list[str]) -> dict:
    data: dict = {}
    for field in fields:
        value = getattr(obj, field, None)
        data[field] = str(value) if isinstance(value, date) else value
    return data


# ---------------------------------------------------------------------------
# Departments
# ---------------------------------------------------------------------------
async def list_departments(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    search: str | None = None,
    status: str | None = None,
    include_archived: bool = False,
) -> CursorPage[Department]:
    school_id = _require_school(ctx)
    return await repository.list_departments(
        session,
        school_id,
        params,
        search=search,
        status=status,
        include_archived=include_archived,
    )


async def get_department_owned(
    session: AsyncSession, ctx: RequestContext, department_id: str
) -> Department:
    school_id = _require_school(ctx)
    dept = await repository.get_department(session, school_id, department_id)
    if dept is None:
        raise NotFoundError("The department was not found.", code="DEPARTMENT_NOT_FOUND")
    return dept


async def create_department(
    session: AsyncSession, ctx: RequestContext, data: DepartmentCreate
) -> Department:
    school_id = _require_school(ctx)
    existing = await repository.get_department_by_code(session, school_id, data.code)
    if existing is not None:
        raise ConflictError(
            "A department with this code already exists.",
            code="DEPARTMENT_CODE_TAKEN",
            details={"code": data.code},
        )
    dept = Department(
        school_id=school_id,
        organization_id=ctx.organization_id,
        code=data.code.strip(),
        name=data.name.strip(),
        description=data.description,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(dept)
    await session.flush()
    await audit(
        session,
        ctx,
        action="DEPARTMENT_CREATED",
        entity_type="department",
        entity_id=dept.id,
        summary=f"Department {dept.code} created",
        after=_snapshot(dept, ["code", "name", "status"]),
    )
    return dept


async def update_department(
    session: AsyncSession,
    ctx: RequestContext,
    dept: Department,
    data: DepartmentUpdate,
) -> Department:
    if dept.version != data.version:
        raise StaleResourceError()
    if dept.status == EntityStatus.ARCHIVED.value or dept.archived_at is not None:
        raise ConflictError(
            "This department is archived and cannot be modified.",
            code="DEPARTMENT_ARCHIVED",
        )
    payload = data.model_dump(exclude_unset=True, exclude={"version"})
    if "code" in payload and payload["code"] is not None:
        payload["code"] = payload["code"].strip()
        other = await repository.get_department_by_code(
            session, dept.school_id, payload["code"]
        )
        if other is not None and other.id != dept.id:
            raise ConflictError(
                "A department with this code already exists.",
                code="DEPARTMENT_CODE_TAKEN",
                details={"code": payload["code"]},
            )
    if "name" in payload and payload["name"] is not None:
        payload["name"] = payload["name"].strip()
    before = _snapshot(dept, ["code", "name", "description", "status"])
    for field, value in payload.items():
        setattr(dept, field, value)
    dept.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="DEPARTMENT_UPDATED",
        entity_type="department",
        entity_id=dept.id,
        summary=f"Department {dept.code} updated",
        before=before,
        after=_snapshot(dept, ["code", "name", "description", "status"]),
    )
    return dept


async def archive_department(
    session: AsyncSession, ctx: RequestContext, dept: Department, version: int
) -> Department:
    if dept.version != version:
        raise StaleResourceError()
    if dept.archived_at is not None or dept.status == EntityStatus.ARCHIVED.value:
        raise ConflictError(
            "This department is already archived.", code="DEPARTMENT_ALREADY_ARCHIVED"
        )
    before = _snapshot(dept, ["status"])
    dept.status = EntityStatus.ARCHIVED.value
    dept.archived_at = datetime.now(UTC)
    dept.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="DEPARTMENT_ARCHIVED",
        entity_type="department",
        entity_id=dept.id,
        summary=f"Department {dept.code} archived",
        before=before,
        after=_snapshot(dept, ["status"]),
    )
    return dept


# ---------------------------------------------------------------------------
# Designations
# ---------------------------------------------------------------------------
async def list_designations(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    search: str | None = None,
    status: str | None = None,
    include_archived: bool = False,
) -> CursorPage[Designation]:
    school_id = _require_school(ctx)
    return await repository.list_designations(
        session,
        school_id,
        params,
        search=search,
        status=status,
        include_archived=include_archived,
    )


async def get_designation_owned(
    session: AsyncSession, ctx: RequestContext, designation_id: str
) -> Designation:
    school_id = _require_school(ctx)
    desig = await repository.get_designation(session, school_id, designation_id)
    if desig is None:
        raise NotFoundError(
            "The designation was not found.", code="DESIGNATION_NOT_FOUND"
        )
    return desig


async def create_designation(
    session: AsyncSession, ctx: RequestContext, data: DesignationCreate
) -> Designation:
    school_id = _require_school(ctx)
    existing = await repository.get_designation_by_code(session, school_id, data.code)
    if existing is not None:
        raise ConflictError(
            "A designation with this code already exists.",
            code="DESIGNATION_CODE_TAKEN",
            details={"code": data.code},
        )
    desig = Designation(
        school_id=school_id,
        organization_id=ctx.organization_id,
        code=data.code.strip(),
        name=data.name.strip(),
        description=data.description,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(desig)
    await session.flush()
    await audit(
        session,
        ctx,
        action="DESIGNATION_CREATED",
        entity_type="designation",
        entity_id=desig.id,
        summary=f"Designation {desig.code} created",
        after=_snapshot(desig, ["code", "name", "status"]),
    )
    return desig


async def update_designation(
    session: AsyncSession,
    ctx: RequestContext,
    desig: Designation,
    data: DesignationUpdate,
) -> Designation:
    if desig.version != data.version:
        raise StaleResourceError()
    if desig.status == EntityStatus.ARCHIVED.value or desig.archived_at is not None:
        raise ConflictError(
            "This designation is archived and cannot be modified.",
            code="DESIGNATION_ARCHIVED",
        )
    payload = data.model_dump(exclude_unset=True, exclude={"version"})
    if "code" in payload and payload["code"] is not None:
        payload["code"] = payload["code"].strip()
        other = await repository.get_designation_by_code(
            session, desig.school_id, payload["code"]
        )
        if other is not None and other.id != desig.id:
            raise ConflictError(
                "A designation with this code already exists.",
                code="DESIGNATION_CODE_TAKEN",
                details={"code": payload["code"]},
            )
    if "name" in payload and payload["name"] is not None:
        payload["name"] = payload["name"].strip()
    before = _snapshot(desig, ["code", "name", "description", "status"])
    for field, value in payload.items():
        setattr(desig, field, value)
    desig.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="DESIGNATION_UPDATED",
        entity_type="designation",
        entity_id=desig.id,
        summary=f"Designation {desig.code} updated",
        before=before,
        after=_snapshot(desig, ["code", "name", "description", "status"]),
    )
    return desig


async def archive_designation(
    session: AsyncSession, ctx: RequestContext, desig: Designation, version: int
) -> Designation:
    if desig.version != version:
        raise StaleResourceError()
    if desig.archived_at is not None or desig.status == EntityStatus.ARCHIVED.value:
        raise ConflictError(
            "This designation is already archived.", code="DESIGNATION_ALREADY_ARCHIVED"
        )
    before = _snapshot(desig, ["status"])
    desig.status = EntityStatus.ARCHIVED.value
    desig.archived_at = datetime.now(UTC)
    desig.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="DESIGNATION_ARCHIVED",
        entity_type="designation",
        entity_id=desig.id,
        summary=f"Designation {desig.code} archived",
        before=before,
        after=_snapshot(desig, ["status"]),
    )
    return desig


# ---------------------------------------------------------------------------
# Employee read helpers
# ---------------------------------------------------------------------------
async def _build_employee_reads(
    session: AsyncSession,
    school_id: str,
    employees: list[Employee],
    *,
    as_of: date,
    include_sensitive: bool = False,
) -> list[EmployeeRead]:
    if not employees:
        return []
    ids = [e.id for e in employees]
    assignments = await repository.get_current_assignments(session, school_id, ids, as_of)
    manager_ids = [
        a.reporting_manager_id
        for a in assignments.values()
        if a.reporting_manager_id
    ]
    manager_names = await repository.get_employee_names(session, manager_ids)
    reads: list[EmployeeRead] = []
    for employee in employees:
        person = employee.person
        assignment = assignments.get(employee.id)
        reads.append(
            EmployeeRead(
                id=employee.id,
                school_id=employee.school_id,
                organization_id=employee.organization_id,
                person_id=employee.person_id,
                employee_code=employee.employee_code,
                employment_type=employee.employment_type,
                status=employee.status,
                joining_date=employee.joining_date,
                employment_start_date=employee.employment_start_date,
                employment_end_date=employee.employment_end_date,
                person_first_name=person.first_name,
                person_last_name=person.last_name,
                person_primary_email=person.primary_email,
                person_primary_phone=person.primary_phone,
                department_id=assignment.department_id if assignment else None,
                department_name=(
                    assignment.department.name
                    if assignment and assignment.department
                    else None
                ),
                designation_id=assignment.designation_id if assignment else None,
                designation_name=(
                    assignment.designation.name
                    if assignment and assignment.designation
                    else None
                ),
                reporting_manager_id=assignment.reporting_manager_id if assignment else None,
                reporting_manager_name=(
                    manager_names.get(assignment.reporting_manager_id)
                    if assignment and assignment.reporting_manager_id
                    else None
                ),
                emergency_contact_name=(
                    employee.emergency_contact_name if include_sensitive else None
                ),
                emergency_contact_phone=(
                    employee.emergency_contact_phone if include_sensitive else None
                ),
                emergency_contact_relationship=(
                    employee.emergency_contact_relationship if include_sensitive else None
                ),
                notes=employee.notes if include_sensitive else None,
                sensitive_included=include_sensitive,
                archived_at=employee.archived_at,
                version=employee.version,
                created_at=employee.created_at,
                updated_at=employee.updated_at,
            )
        )
    return reads


def _validate_employment_dates(
    joining_date: date,
    employment_start_date: date,
    employment_end_date: date | None,
) -> None:
    if employment_end_date is not None and employment_end_date < employment_start_date:
        raise InvalidRequestError(
            "Employment end date must be on or after the start date.",
            code="EMPLOYEE_INVALID_DATES",
        )
    if employment_end_date is not None and joining_date > employment_end_date:
        raise InvalidRequestError(
            "Joining date cannot be after the employment end date.",
            code="EMPLOYEE_INVALID_DATES",
        )


async def _get_person(session: AsyncSession, organization_id: str, person_id: str) -> Person:
    stmt = select(Person).where(
        Person.id == person_id,
        Person.organization_id == organization_id,
        Person.deleted_at.is_(None),
    )
    person = (await session.scalars(stmt)).first()
    if person is None:
        raise NotFoundError("The person was not found.", code="PERSON_NOT_FOUND")
    return person


async def _validate_department_active(
    session: AsyncSession, school_id: str, department_id: str | None
) -> Department | None:
    if department_id is None:
        return None
    dept = await repository.get_department(session, school_id, department_id)
    if dept is None:
        raise NotFoundError("The department was not found.", code="DEPARTMENT_NOT_FOUND")
    if dept.status != EntityStatus.ACTIVE.value:
        raise ConflictError(
            "The department is archived and cannot be assigned.",
            code="DEPARTMENT_ARCHIVED",
        )
    return dept


async def _validate_designation_active(
    session: AsyncSession, school_id: str, designation_id: str | None
) -> Designation | None:
    if designation_id is None:
        return None
    desig = await repository.get_designation(session, school_id, designation_id)
    if desig is None:
        raise NotFoundError(
            "The designation was not found.", code="DESIGNATION_NOT_FOUND"
        )
    if desig.status != EntityStatus.ACTIVE.value:
        raise ConflictError(
            "The designation is archived and cannot be assigned.",
            code="DESIGNATION_ARCHIVED",
        )
    return desig


async def _validate_manager(
    session: AsyncSession,
    school_id: str,
    manager_id: str | None,
    *,
    employee_id: str | None,
) -> Employee | None:
    if manager_id is None:
        return None
    if employee_id is not None and manager_id == employee_id:
        raise InvalidRequestError(
            "An employee cannot be their own reporting manager.",
            code="EMPLOYEE_MANAGER_INVALID",
        )
    manager = await repository.get_employee(session, school_id, manager_id)
    if manager is None:
        raise NotFoundError(
            "The reporting manager was not found.", code="EMPLOYEE_MANAGER_INVALID"
        )
    if manager.archived_at is not None:
        raise ConflictError(
            "The reporting manager is archived and cannot be assigned.",
            code="EMPLOYEE_MANAGER_ARCHIVED",
        )
    return manager


# ---------------------------------------------------------------------------
# Employees
# ---------------------------------------------------------------------------
async def list_employees(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    search: str | None = None,
    status: str | None = None,
    employment_type: str | None = None,
    department_id: str | None = None,
    designation_id: str | None = None,
    include_archived: bool = False,
) -> CursorPage[EmployeeRead]:
    school_id = _require_school(ctx)
    today = await school_local_today(session, school_id)
    page = await repository.list_employees(
        session,
        school_id,
        params,
        today=today,
        search=search,
        status=status,
        employment_type=employment_type,
        department_id=department_id,
        designation_id=designation_id,
        include_archived=include_archived,
    )
    items = await _build_employee_reads(
        session, school_id, page.items, as_of=today, include_sensitive=False
    )
    return CursorPage(items=items, next_cursor=page.next_cursor, has_more=page.has_more)


async def get_employee_owned(
    session: AsyncSession, ctx: RequestContext, employee_id: str
) -> Employee:
    school_id = _require_school(ctx)
    employee = await repository.get_employee(session, school_id, employee_id)
    if employee is None:
        raise NotFoundError("The employee was not found.", code="EMPLOYEE_NOT_FOUND")
    return employee


async def read_employee_detail(
    session: AsyncSession, ctx: RequestContext, employee_id: str
) -> EmployeeRead:
    school_id = _require_school(ctx)
    employee = await get_employee_owned(session, ctx, employee_id)
    today = await school_local_today(session, school_id)
    include_sensitive = ctx.effective_scope_for(P_EMPLOYEE_SENSITIVE_READ.code) is not None
    reads = await _build_employee_reads(
        session,
        school_id,
        [employee],
        as_of=today,
        include_sensitive=include_sensitive,
    )
    if include_sensitive:
        await audit(
            session,
            ctx,
            action="EMPLOYEE_SENSITIVE_ACCESSED",
            entity_type="employee",
            entity_id=employee.id,
            summary="Sensitive employee fields viewed",
        )
    return reads[0]


async def create_employee(
    session: AsyncSession, ctx: RequestContext, data: EmployeeCreate
) -> EmployeeRead:
    school_id = _require_school(ctx)
    person = await _get_person(session, ctx.organization_id, data.person_id)
    if await repository.get_employee_by_person(session, school_id, data.person_id):
        raise ConflictError(
            "This person already has an employee record at this school.",
            code="EMPLOYEE_PERSON_TAKEN",
            details={"person_id": data.person_id},
        )
    if await repository.get_employee_by_code(session, school_id, data.employee_code):
        raise ConflictError(
            "This employee code is already in use.",
            code="EMPLOYEE_CODE_TAKEN",
            details={"employee_code": data.employee_code},
        )

    employment_start_date = data.employment_start_date or data.joining_date
    _validate_employment_dates(
        data.joining_date, employment_start_date, data.employment_end_date
    )

    await _validate_department_active(session, school_id, data.department_id)
    await _validate_designation_active(session, school_id, data.designation_id)
    await _validate_manager(session, school_id, data.reporting_manager_id, employee_id=None)

    employee = Employee(
        school_id=school_id,
        organization_id=ctx.organization_id,
        person_id=data.person_id,
        employee_code=data.employee_code.strip(),
        employment_type=data.employment_type.value,
        status=data.status.value,
        joining_date=data.joining_date,
        employment_start_date=employment_start_date,
        employment_end_date=data.employment_end_date,
        emergency_contact_name=data.emergency_contact_name,
        emergency_contact_phone=data.emergency_contact_phone,
        emergency_contact_relationship=data.emergency_contact_relationship,
        notes=data.notes,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(employee)
    await session.flush()

    assignment_created = None
    if any(
        value is not None
        for value in (
            data.department_id,
            data.designation_id,
            data.reporting_manager_id,
        )
    ):
        start = data.assignment_start_date or employment_start_date
        if start < employment_start_date:
            raise InvalidRequestError(
                "Assignment start date cannot be before employment start date.",
                code="EMPLOYEE_ASSIGNMENT_INVALID_DATES",
            )
        if employee.employment_end_date and start > employee.employment_end_date:
            raise InvalidRequestError(
                "Assignment start date cannot be after employment end date.",
                code="EMPLOYEE_ASSIGNMENT_INVALID_DATES",
            )
        assignment_created = EmployeeAssignment(
            school_id=school_id,
            organization_id=ctx.organization_id,
            employee_id=employee.id,
            department_id=data.department_id,
            designation_id=data.designation_id,
            reporting_manager_id=data.reporting_manager_id,
            start_date=start,
            notes="Initial assignment",
            created_by_id=ctx.user_id,
            updated_by_id=ctx.user_id,
        )
        session.add(assignment_created)
        await session.flush()

    await audit(
        session,
        ctx,
        action="EMPLOYEE_CREATED",
        entity_type="employee",
        entity_id=employee.id,
        summary=(
            f"Employee {employee.employee_code} created for "
            f"{person.first_name} {person.last_name or ''}".strip()
        ),
        after=_snapshot(employee, _EMPLOYEE_AUDIT_FIELDS),
    )
    if assignment_created is not None:
        await audit(
            session,
            ctx,
            action="EMPLOYEE_ASSIGNMENT_CREATED",
            entity_type="employee_assignment",
            entity_id=assignment_created.id,
            summary=f"Initial assignment recorded for employee {employee.employee_code}",
            after=_snapshot(assignment_created, _ASSIGNMENT_AUDIT_FIELDS),
        )

    today = await school_local_today(session, school_id)
    reloaded = await repository.get_employee(session, school_id, employee.id)
    reads = await _build_employee_reads(
        session, school_id, [reloaded or employee], as_of=today, include_sensitive=False
    )
    return reads[0]


async def update_employee(
    session: AsyncSession,
    ctx: RequestContext,
    employee: Employee,
    data: EmployeeUpdate,
) -> EmployeeRead:
    if employee.version != data.version:
        raise StaleResourceError()
    if employee.archived_at is not None:
        raise ConflictError(
            "This employee is archived and cannot be modified.",
            code="EMPLOYEE_ARCHIVED",
        )
    payload = data.model_dump(exclude_unset=True, exclude={"version"})
    if "employee_code" in payload and payload["employee_code"] is not None:
        payload["employee_code"] = payload["employee_code"].strip()
        other = await repository.get_employee_by_code(
            session, employee.school_id, payload["employee_code"]
        )
        if other is not None and other.id != employee.id:
            raise ConflictError(
                "This employee code is already in use.",
                code="EMPLOYEE_CODE_TAKEN",
                details={"employee_code": payload["employee_code"]},
            )

    new_joining = payload.get("joining_date", employee.joining_date)
    new_start = payload.get("employment_start_date", employee.employment_start_date)
    new_end = payload.get("employment_end_date", employee.employment_end_date)
    _validate_employment_dates(new_joining, new_start, new_end)

    before = _snapshot(employee, _EMPLOYEE_AUDIT_FIELDS)
    for field, value in payload.items():
        if field in ("employment_type", "status") and value is not None:
            setattr(employee, field, value.value if hasattr(value, "value") else value)
        else:
            setattr(employee, field, value)
    employee.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="EMPLOYEE_UPDATED",
        entity_type="employee",
        entity_id=employee.id,
        summary=f"Employee {employee.employee_code} updated",
        before=before,
        after=_snapshot(employee, _EMPLOYEE_AUDIT_FIELDS),
    )
    today = await school_local_today(session, employee.school_id)
    reads = await _build_employee_reads(
        session, employee.school_id, [employee], as_of=today, include_sensitive=False
    )
    return reads[0]


async def archive_employee(
    session: AsyncSession, ctx: RequestContext, employee: Employee, version: int
) -> None:
    if employee.version != version:
        raise StaleResourceError()
    if employee.archived_at is not None:
        raise ConflictError(
            "This employee is already archived.", code="EMPLOYEE_ALREADY_ARCHIVED"
        )
    before = _snapshot(employee, _EMPLOYEE_AUDIT_FIELDS)
    employee.archived_at = datetime.now(UTC)
    employee.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="EMPLOYEE_ARCHIVED",
        entity_type="employee",
        entity_id=employee.id,
        summary=f"Employee {employee.employee_code} archived",
        before=before,
        after=_snapshot(employee, _EMPLOYEE_AUDIT_FIELDS),
    )


# ---------------------------------------------------------------------------
# Employee assignments
# ---------------------------------------------------------------------------
async def _assignment_read(
    session: AsyncSession, assignment: EmployeeAssignment
) -> AssignmentRead:
    manager_name = None
    if assignment.reporting_manager_id:
        names = await repository.get_employee_names(
            session, [assignment.reporting_manager_id]
        )
        manager_name = names.get(assignment.reporting_manager_id)
    return AssignmentRead(
        id=assignment.id,
        school_id=assignment.school_id,
        organization_id=assignment.organization_id,
        employee_id=assignment.employee_id,
        department_id=assignment.department_id,
        department_name=(
            assignment.department.name if assignment.department else None
        ),
        designation_id=assignment.designation_id,
        designation_name=(
            assignment.designation.name if assignment.designation else None
        ),
        reporting_manager_id=assignment.reporting_manager_id,
        reporting_manager_name=manager_name,
        start_date=assignment.start_date,
        end_date=assignment.end_date,
        status=assignment.status,
        notes=assignment.notes,
        version=assignment.version,
        created_at=assignment.created_at,
        updated_at=assignment.updated_at,
    )


async def list_assignments(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    employee_id: str | None = None,
    status: str | None = None,
) -> CursorPage[AssignmentRead]:
    school_id = _require_school(ctx)
    page = await repository.list_assignments(
        session, school_id, params, employee_id=employee_id, status=status
    )
    items = [await _assignment_read(session, a) for a in page.items]
    return CursorPage(items=items, next_cursor=page.next_cursor, has_more=page.has_more)


async def get_assignment_owned(
    session: AsyncSession, ctx: RequestContext, assignment_id: str
) -> EmployeeAssignment:
    school_id = _require_school(ctx)
    assignment = await repository.get_assignment(session, school_id, assignment_id)
    if assignment is None:
        raise NotFoundError(
            "The employee assignment was not found.",
            code="EMPLOYEE_ASSIGNMENT_NOT_FOUND",
        )
    return assignment


async def read_assignment(
    session: AsyncSession, ctx: RequestContext, assignment_id: str
) -> AssignmentRead:
    assignment = await get_assignment_owned(session, ctx, assignment_id)
    return await _assignment_read(session, assignment)


async def create_assignment(
    session: AsyncSession, ctx: RequestContext, data: AssignmentCreate
) -> AssignmentRead:
    school_id = _require_school(ctx)
    employee = await repository.get_employee(session, school_id, data.employee_id)
    if employee is None:
        raise NotFoundError("The employee was not found.", code="EMPLOYEE_NOT_FOUND")
    if employee.archived_at is not None:
        raise ConflictError(
            "Assignments cannot be added to an archived employee.",
            code="EMPLOYEE_ARCHIVED",
        )
    if data.end_date is not None and data.end_date < data.start_date:
        raise InvalidRequestError(
            "Assignment end date must be on or after the start date.",
            code="EMPLOYEE_ASSIGNMENT_INVALID_DATES",
        )
    if data.start_date < employee.employment_start_date:
        raise InvalidRequestError(
            "Assignment start date cannot be before employment start date.",
            code="EMPLOYEE_ASSIGNMENT_INVALID_DATES",
        )
    if employee.employment_end_date is not None:
        if data.start_date > employee.employment_end_date:
            raise InvalidRequestError(
                "Assignment start date cannot be after employment end date.",
                code="EMPLOYEE_ASSIGNMENT_INVALID_DATES",
            )
        if data.end_date is not None and data.end_date > employee.employment_end_date:
            raise InvalidRequestError(
                "Assignment end date cannot be after employment end date.",
                code="EMPLOYEE_ASSIGNMENT_INVALID_DATES",
            )
    await _validate_department_active(session, school_id, data.department_id)
    await _validate_designation_active(session, school_id, data.designation_id)
    await _validate_manager(
        session, school_id, data.reporting_manager_id, employee_id=employee.id
    )

    await advisory_lock(session, f"hr:employee:{employee.id}")
    if await repository.has_overlapping_assignment(
        session, school_id, employee.id, data.start_date, data.end_date
    ):
        raise ConflictError(
            "An active assignment already covers part of this date range.",
            code="EMPLOYEE_ASSIGNMENT_OVERLAP",
        )

    assignment = EmployeeAssignment(
        school_id=school_id,
        organization_id=ctx.organization_id,
        employee_id=employee.id,
        department_id=data.department_id,
        designation_id=data.designation_id,
        reporting_manager_id=data.reporting_manager_id,
        start_date=data.start_date,
        end_date=data.end_date,
        notes=data.notes,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(assignment)
    try:
        await session.flush()
    except Exception as exc:
        from sqlalchemy.exc import IntegrityError as _IntegrityError

        if isinstance(exc, _IntegrityError) and "uq_employee_assignments_one_open_active" in str(
            exc.orig or exc
        ):
            raise ConflictError(
                "An active assignment already covers part of this date range.",
                code="EMPLOYEE_ASSIGNMENT_OVERLAP",
            ) from exc
        raise
    await audit(
        session,
        ctx,
        action="EMPLOYEE_ASSIGNMENT_CREATED",
        entity_type="employee_assignment",
        entity_id=assignment.id,
        summary=f"Assignment created for employee {employee.employee_code}",
        after=_snapshot(assignment, _ASSIGNMENT_AUDIT_FIELDS),
    )
    reloaded = await repository.get_assignment(session, school_id, assignment.id)
    return await _assignment_read(session, reloaded or assignment)


async def update_assignment(
    session: AsyncSession,
    ctx: RequestContext,
    assignment: EmployeeAssignment,
    data: AssignmentUpdate,
) -> AssignmentRead:
    if assignment.version != data.version:
        raise StaleResourceError()
    payload = data.model_dump(exclude_unset=True, exclude={"version"})
    new_status = (
        payload.get("status").value
        if payload.get("status") is not None
        else assignment.status
    )
    if assignment.status == EmployeeAssignmentStatus.ENDED.value and new_status == EmployeeAssignmentStatus.ACTIVE.value:
        raise ConflictError(
            "An ended assignment cannot be reopened. Create a new assignment instead.",
            code="EMPLOYEE_ASSIGNMENT_ENDED",
        )
    new_end = payload.get("end_date", assignment.end_date)
    if new_status == EmployeeAssignmentStatus.ENDED.value and "end_date" not in payload:
        today = await school_local_today(session, assignment.school_id)
        new_end = max(today, assignment.start_date)
    if new_end is not None and new_end < assignment.start_date:
        raise InvalidRequestError(
            "Assignment end date must be on or after the start date.",
            code="EMPLOYEE_ASSIGNMENT_INVALID_DATES",
        )

    employee = await repository.get_employee(
        session, assignment.school_id, assignment.employee_id
    )
    if (
        employee is not None
        and employee.employment_end_date is not None
        and new_end is not None
        and new_end > employee.employment_end_date
    ):
        raise InvalidRequestError(
            "Assignment end date cannot be after employment end date.",
            code="EMPLOYEE_ASSIGNMENT_INVALID_DATES",
        )

    await advisory_lock(session, f"hr:employee:{assignment.employee_id}")
    if new_status == EmployeeAssignmentStatus.ACTIVE.value and await repository.has_overlapping_assignment(
        session,
        assignment.school_id,
        assignment.employee_id,
        assignment.start_date,
        new_end,
        exclude_id=assignment.id,
    ):
        raise ConflictError(
            "An active assignment already covers part of this date range.",
            code="EMPLOYEE_ASSIGNMENT_OVERLAP",
        )

    before = _snapshot(assignment, _ASSIGNMENT_AUDIT_FIELDS)
    assignment.end_date = new_end
    assignment.status = new_status
    if "notes" in payload:
        assignment.notes = payload["notes"]
    assignment.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="EMPLOYEE_ASSIGNMENT_ENDED"
        if new_status == EmployeeAssignmentStatus.ENDED.value
        and before.get("status") != EmployeeAssignmentStatus.ENDED.value
        else "EMPLOYEE_ASSIGNMENT_UPDATED",
        entity_type="employee_assignment",
        entity_id=assignment.id,
        summary="Employee assignment updated",
        before=before,
        after=_snapshot(assignment, _ASSIGNMENT_AUDIT_FIELDS),
    )
    return await _assignment_read(session, assignment)
