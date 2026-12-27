"""HR employee data access — school-scoped."""
from __future__ import annotations

from datetime import date

from sqlalchemy import exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.pagination import CursorPage, CursorParams
from app.db.repository import paginate_cursor
from app.modules.hr.employees.models import (
    Department,
    Designation,
    Employee,
    EmployeeAssignment,
)
from app.modules.hr.enums import EmployeeAssignmentStatus, EntityStatus
from app.modules.people.models import Person


# ---------------------------------------------------------------------------
# Departments
# ---------------------------------------------------------------------------
async def get_department(
    session: AsyncSession, school_id: str, department_id: str
) -> Department | None:
    stmt = select(Department).where(
        Department.id == department_id,
        Department.school_id == school_id,
        Department.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def get_department_by_code(
    session: AsyncSession, school_id: str, code: str
) -> Department | None:
    stmt = select(Department).where(
        Department.school_id == school_id,
        func.lower(Department.code) == code.strip().lower(),
        Department.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def list_departments(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    search: str | None = None,
    status: str | None = None,
    include_archived: bool = False,
) -> CursorPage[Department]:
    stmt = select(Department).where(
        Department.school_id == school_id,
        Department.deleted_at.is_(None),
    )
    if status:
        stmt = stmt.where(Department.status == status)
    elif not include_archived:
        stmt = stmt.where(Department.status == EntityStatus.ACTIVE.value)
    if search:
        pattern = f"%{search.strip().lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(Department.name).like(pattern),
                func.lower(Department.code).like(pattern),
            )
        )
    return await paginate_cursor(session, stmt, params, model=Department)


# ---------------------------------------------------------------------------
# Designations
# ---------------------------------------------------------------------------
async def get_designation(
    session: AsyncSession, school_id: str, designation_id: str
) -> Designation | None:
    stmt = select(Designation).where(
        Designation.id == designation_id,
        Designation.school_id == school_id,
        Designation.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def get_designation_by_code(
    session: AsyncSession, school_id: str, code: str
) -> Designation | None:
    stmt = select(Designation).where(
        Designation.school_id == school_id,
        func.lower(Designation.code) == code.strip().lower(),
        Designation.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def list_designations(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    search: str | None = None,
    status: str | None = None,
    include_archived: bool = False,
) -> CursorPage[Designation]:
    stmt = select(Designation).where(
        Designation.school_id == school_id,
        Designation.deleted_at.is_(None),
    )
    if status:
        stmt = stmt.where(Designation.status == status)
    elif not include_archived:
        stmt = stmt.where(Designation.status == EntityStatus.ACTIVE.value)
    if search:
        pattern = f"%{search.strip().lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(Designation.name).like(pattern),
                func.lower(Designation.code).like(pattern),
            )
        )
    return await paginate_cursor(session, stmt, params, model=Designation)


# ---------------------------------------------------------------------------
# Employees
# ---------------------------------------------------------------------------
async def get_employee(
    session: AsyncSession, school_id: str, employee_id: str
) -> Employee | None:
    stmt = (
        select(Employee)
        .options(selectinload(Employee.person))
        .where(
            Employee.id == employee_id,
            Employee.school_id == school_id,
            Employee.deleted_at.is_(None),
        )
    )
    return (await session.scalars(stmt)).first()


async def get_employee_by_person(
    session: AsyncSession, school_id: str, person_id: str
) -> Employee | None:
    stmt = select(Employee).where(
        Employee.school_id == school_id,
        Employee.person_id == person_id,
        Employee.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def get_employee_by_code(
    session: AsyncSession, school_id: str, employee_code: str
) -> Employee | None:
    stmt = select(Employee).where(
        Employee.school_id == school_id,
        func.lower(Employee.employee_code) == employee_code.strip().lower(),
        Employee.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def list_employees(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    today: date,
    search: str | None = None,
    status: str | None = None,
    employment_type: str | None = None,
    department_id: str | None = None,
    designation_id: str | None = None,
    include_archived: bool = False,
) -> CursorPage[Employee]:
    stmt = (
        select(Employee)
        .join(Person, Employee.person_id == Person.id)
        .options(selectinload(Employee.person))
        .where(
            Employee.school_id == school_id,
            Employee.deleted_at.is_(None),
            Person.deleted_at.is_(None),
        )
    )
    if not include_archived:
        stmt = stmt.where(Employee.archived_at.is_(None))
    if status:
        stmt = stmt.where(Employee.status == status)
    if employment_type:
        stmt = stmt.where(Employee.employment_type == employment_type)
    if search:
        pattern = f"%{search.strip().lower()}%"
        full_name = func.lower(func.concat_ws(" ", Person.first_name, Person.last_name))
        stmt = stmt.where(
            or_(
                full_name.like(pattern),
                func.lower(Employee.employee_code).like(pattern),
                func.lower(func.coalesce(Person.primary_email, "")).like(pattern),
                func.coalesce(Person.primary_phone, "").like(pattern),
            )
        )
    if department_id:
        stmt = stmt.where(
            exists(
                select(EmployeeAssignment.id).where(
                    EmployeeAssignment.employee_id == Employee.id,
                    EmployeeAssignment.school_id == school_id,
                    EmployeeAssignment.department_id == department_id,
                    EmployeeAssignment.status == EmployeeAssignmentStatus.ACTIVE.value,
                    EmployeeAssignment.deleted_at.is_(None),
                    EmployeeAssignment.start_date <= today,
                    or_(
                        EmployeeAssignment.end_date.is_(None),
                        EmployeeAssignment.end_date >= today,
                    ),
                )
            )
        )
    if designation_id:
        stmt = stmt.where(
            exists(
                select(EmployeeAssignment.id).where(
                    EmployeeAssignment.employee_id == Employee.id,
                    EmployeeAssignment.school_id == school_id,
                    EmployeeAssignment.designation_id == designation_id,
                    EmployeeAssignment.status == EmployeeAssignmentStatus.ACTIVE.value,
                    EmployeeAssignment.deleted_at.is_(None),
                    EmployeeAssignment.start_date <= today,
                    or_(
                        EmployeeAssignment.end_date.is_(None),
                        EmployeeAssignment.end_date >= today,
                    ),
                )
            )
        )
    return await paginate_cursor(session, stmt, params, model=Employee)


async def get_current_assignments(
    session: AsyncSession, school_id: str, employee_ids: list[str], as_of: date
) -> dict[str, EmployeeAssignment]:
    """Fetch the effective ACTIVE assignment for each employee in one query."""
    if not employee_ids:
        return {}
    stmt = (
        select(EmployeeAssignment)
        .options(
            selectinload(EmployeeAssignment.department),
            selectinload(EmployeeAssignment.designation),
        )
        .where(
            EmployeeAssignment.school_id == school_id,
            EmployeeAssignment.employee_id.in_(employee_ids),
            EmployeeAssignment.status == EmployeeAssignmentStatus.ACTIVE.value,
            EmployeeAssignment.deleted_at.is_(None),
            EmployeeAssignment.start_date <= as_of,
            or_(
                EmployeeAssignment.end_date.is_(None),
                EmployeeAssignment.end_date >= as_of,
            ),
        )
        .order_by(EmployeeAssignment.start_date.desc())
    )
    result: dict[str, EmployeeAssignment] = {}
    for assignment in (await session.scalars(stmt)).all():
        result.setdefault(assignment.employee_id, assignment)
    return result


async def get_employee_names(
    session: AsyncSession, employee_ids: list[str]
) -> dict[str, str]:
    if not employee_ids:
        return {}
    stmt = (
        select(Employee.id, Person.first_name, Person.last_name)
        .join(Person, Employee.person_id == Person.id)
        .where(Employee.id.in_(employee_ids))
    )
    names: dict[str, str] = {}
    for emp_id, first, last in (await session.execute(stmt)).all():
        names[emp_id] = " ".join(filter(None, [first, last]))
    return names


# ---------------------------------------------------------------------------
# Employee assignments
# ---------------------------------------------------------------------------
async def get_assignment(
    session: AsyncSession, school_id: str, assignment_id: str
) -> EmployeeAssignment | None:
    stmt = (
        select(EmployeeAssignment)
        .options(
            selectinload(EmployeeAssignment.department),
            selectinload(EmployeeAssignment.designation),
        )
        .where(
            EmployeeAssignment.id == assignment_id,
            EmployeeAssignment.school_id == school_id,
            EmployeeAssignment.deleted_at.is_(None),
        )
    )
    return (await session.scalars(stmt)).first()


async def list_assignments(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    employee_id: str | None = None,
    status: str | None = None,
) -> CursorPage[EmployeeAssignment]:
    stmt = (
        select(EmployeeAssignment)
        .options(
            selectinload(EmployeeAssignment.department),
            selectinload(EmployeeAssignment.designation),
        )
        .where(
            EmployeeAssignment.school_id == school_id,
            EmployeeAssignment.deleted_at.is_(None),
        )
    )
    if employee_id:
        stmt = stmt.where(EmployeeAssignment.employee_id == employee_id)
    if status:
        stmt = stmt.where(EmployeeAssignment.status == status)
    return await paginate_cursor(session, stmt, params, model=EmployeeAssignment)


async def has_overlapping_assignment(
    session: AsyncSession,
    school_id: str,
    employee_id: str,
    start_date: date,
    end_date: date | None,
    *,
    exclude_id: str | None = None,
) -> bool:
    stmt = select(EmployeeAssignment.id).where(
        EmployeeAssignment.school_id == school_id,
        EmployeeAssignment.employee_id == employee_id,
        EmployeeAssignment.status == EmployeeAssignmentStatus.ACTIVE.value,
        EmployeeAssignment.deleted_at.is_(None),
        _overlap_condition(start_date, end_date),
    )
    if exclude_id:
        stmt = stmt.where(EmployeeAssignment.id != exclude_id)
    return (await session.scalars(stmt)).first() is not None


def _overlap_condition(start_date: date, end_date: date | None):
    # existing.start <= new.end  AND  (existing.end IS NULL OR existing.end >= new.start)
    conditions = [
        or_(
            EmployeeAssignment.end_date.is_(None),
            EmployeeAssignment.end_date >= start_date,
        )
    ]
    if end_date is not None:
        conditions.append(EmployeeAssignment.start_date <= end_date)
    return conditions[0] if len(conditions) == 1 else conditions[0] & conditions[1]
