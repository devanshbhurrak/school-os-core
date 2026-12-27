"""HR employee, department, designation and assignment routes."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status

from app.core.authz import require
from app.core.context import RequestContext
from app.core.pagination import CursorPage, CursorParams
from app.db.session import SessionDep
from app.modules.hr.employees import service
from app.modules.hr.employees.schemas import (
    AssignmentCreate,
    AssignmentRead,
    AssignmentUpdate,
    DepartmentCreate,
    DepartmentRead,
    DepartmentUpdate,
    DesignationCreate,
    DesignationRead,
    DesignationUpdate,
    EmployeeArchive,
    EmployeeCreate,
    EmployeeRead,
    EmployeeUpdate,
)
from app.modules.hr.enums import EmployeeAssignmentStatus, EmployeeStatus, EmploymentType
from app.modules.hr.permissions import (
    P_ASSIGNMENT_CREATE,
    P_ASSIGNMENT_LIST,
    P_ASSIGNMENT_READ,
    P_ASSIGNMENT_UPDATE,
    P_DEPARTMENT_ARCHIVE,
    P_DEPARTMENT_CREATE,
    P_DEPARTMENT_LIST,
    P_DEPARTMENT_READ,
    P_DEPARTMENT_UPDATE,
    P_DESIGNATION_ARCHIVE,
    P_DESIGNATION_CREATE,
    P_DESIGNATION_LIST,
    P_DESIGNATION_READ,
    P_DESIGNATION_UPDATE,
    P_EMPLOYEE_ARCHIVE,
    P_EMPLOYEE_CREATE,
    P_EMPLOYEE_LIST,
    P_EMPLOYEE_READ,
    P_EMPLOYEE_UPDATE,
)

router = APIRouter(tags=["hr-employees"])


# ---------------------------------------------------------------------------
# Departments
# ---------------------------------------------------------------------------
@router.get("/departments", response_model=CursorPage[DepartmentRead])
async def list_departments(
    params: CursorParams = Depends(),
    search: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    include_archived: bool = Query(default=False),
    ctx: RequestContext = Depends(require(P_DEPARTMENT_LIST)),
    session: SessionDep = None,
):
    return await service.list_departments(
        session,
        ctx,
        params,
        search=search,
        status=status_filter,
        include_archived=include_archived,
    )


@router.get("/departments/{department_id}", response_model=DepartmentRead)
async def get_department(
    department_id: str,
    ctx: RequestContext = Depends(require(P_DEPARTMENT_READ)),
    session: SessionDep = None,
):
    return await service.get_department_owned(session, ctx, department_id)


@router.post(
    "/departments", response_model=DepartmentRead, status_code=status.HTTP_201_CREATED
)
async def create_department(
    data: DepartmentCreate,
    ctx: RequestContext = Depends(require(P_DEPARTMENT_CREATE)),
    session: SessionDep = None,
):
    return await service.create_department(session, ctx, data)


@router.patch("/departments/{department_id}", response_model=DepartmentRead)
async def update_department(
    department_id: str,
    data: DepartmentUpdate,
    ctx: RequestContext = Depends(require(P_DEPARTMENT_UPDATE)),
    session: SessionDep = None,
):
    dept = await service.get_department_owned(session, ctx, department_id)
    return await service.update_department(session, ctx, dept, data)


@router.post("/departments/{department_id}/archive", response_model=DepartmentRead)
async def archive_department(
    department_id: str,
    data: EmployeeArchive,
    ctx: RequestContext = Depends(require(P_DEPARTMENT_ARCHIVE)),
    session: SessionDep = None,
):
    dept = await service.get_department_owned(session, ctx, department_id)
    return await service.archive_department(session, ctx, dept, data.version)


# ---------------------------------------------------------------------------
# Designations
# ---------------------------------------------------------------------------
@router.get("/designations", response_model=CursorPage[DesignationRead])
async def list_designations(
    params: CursorParams = Depends(),
    search: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    include_archived: bool = Query(default=False),
    ctx: RequestContext = Depends(require(P_DESIGNATION_LIST)),
    session: SessionDep = None,
):
    return await service.list_designations(
        session,
        ctx,
        params,
        search=search,
        status=status_filter,
        include_archived=include_archived,
    )


@router.get("/designations/{designation_id}", response_model=DesignationRead)
async def get_designation(
    designation_id: str,
    ctx: RequestContext = Depends(require(P_DESIGNATION_READ)),
    session: SessionDep = None,
):
    return await service.get_designation_owned(session, ctx, designation_id)


@router.post(
    "/designations",
    response_model=DesignationRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_designation(
    data: DesignationCreate,
    ctx: RequestContext = Depends(require(P_DESIGNATION_CREATE)),
    session: SessionDep = None,
):
    return await service.create_designation(session, ctx, data)


@router.patch("/designations/{designation_id}", response_model=DesignationRead)
async def update_designation(
    designation_id: str,
    data: DesignationUpdate,
    ctx: RequestContext = Depends(require(P_DESIGNATION_UPDATE)),
    session: SessionDep = None,
):
    desig = await service.get_designation_owned(session, ctx, designation_id)
    return await service.update_designation(session, ctx, desig, data)


@router.post("/designations/{designation_id}/archive", response_model=DesignationRead)
async def archive_designation(
    designation_id: str,
    data: EmployeeArchive,
    ctx: RequestContext = Depends(require(P_DESIGNATION_ARCHIVE)),
    session: SessionDep = None,
):
    desig = await service.get_designation_owned(session, ctx, designation_id)
    return await service.archive_designation(session, ctx, desig, data.version)


# ---------------------------------------------------------------------------
# Employees
# ---------------------------------------------------------------------------
@router.get("/employees", response_model=CursorPage[EmployeeRead])
async def list_employees(
    params: CursorParams = Depends(),
    search: str | None = Query(default=None),
    status_filter: EmployeeStatus | None = Query(default=None, alias="status"),
    employment_type: EmploymentType | None = Query(default=None),
    department_id: str | None = Query(default=None),
    designation_id: str | None = Query(default=None),
    include_archived: bool = Query(default=False),
    ctx: RequestContext = Depends(require(P_EMPLOYEE_LIST)),
    session: SessionDep = None,
):
    return await service.list_employees(
        session,
        ctx,
        params,
        search=search,
        status=status_filter.value if status_filter else None,
        employment_type=employment_type.value if employment_type else None,
        department_id=department_id,
        designation_id=designation_id,
        include_archived=include_archived,
    )


@router.get("/employees/{employee_id}", response_model=EmployeeRead)
async def get_employee(
    employee_id: str,
    ctx: RequestContext = Depends(require(P_EMPLOYEE_READ)),
    session: SessionDep = None,
):
    return await service.read_employee_detail(session, ctx, employee_id)


@router.post(
    "/employees", response_model=EmployeeRead, status_code=status.HTTP_201_CREATED
)
async def create_employee(
    data: EmployeeCreate,
    ctx: RequestContext = Depends(require(P_EMPLOYEE_CREATE)),
    session: SessionDep = None,
):
    return await service.create_employee(session, ctx, data)


@router.patch("/employees/{employee_id}", response_model=EmployeeRead)
async def update_employee(
    employee_id: str,
    data: EmployeeUpdate,
    ctx: RequestContext = Depends(require(P_EMPLOYEE_UPDATE)),
    session: SessionDep = None,
):
    employee = await service.get_employee_owned(session, ctx, employee_id)
    return await service.update_employee(session, ctx, employee, data)


@router.post("/employees/{employee_id}/archive", status_code=status.HTTP_204_NO_CONTENT)
async def archive_employee(
    employee_id: str,
    data: EmployeeArchive,
    ctx: RequestContext = Depends(require(P_EMPLOYEE_ARCHIVE)),
    session: SessionDep = None,
):
    employee = await service.get_employee_owned(session, ctx, employee_id)
    await service.archive_employee(session, ctx, employee, data.version)


# ---------------------------------------------------------------------------
# Employee assignments (effective-dated history)
# ---------------------------------------------------------------------------
@router.get("/employee-assignments", response_model=CursorPage[AssignmentRead])
async def list_employee_assignments(
    params: CursorParams = Depends(),
    employee_id: str | None = Query(default=None),
    status_filter: EmployeeAssignmentStatus | None = Query(default=None, alias="status"),
    ctx: RequestContext = Depends(require(P_ASSIGNMENT_LIST)),
    session: SessionDep = None,
):
    return await service.list_assignments(
        session,
        ctx,
        params,
        employee_id=employee_id,
        status=status_filter.value if status_filter else None,
    )


@router.get("/employee-assignments/{assignment_id}", response_model=AssignmentRead)
async def get_employee_assignment(
    assignment_id: str,
    ctx: RequestContext = Depends(require(P_ASSIGNMENT_READ)),
    session: SessionDep = None,
):
    return await service.read_assignment(session, ctx, assignment_id)


@router.post(
    "/employee-assignments",
    response_model=AssignmentRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_employee_assignment(
    data: AssignmentCreate,
    ctx: RequestContext = Depends(require(P_ASSIGNMENT_CREATE)),
    session: SessionDep = None,
):
    return await service.create_assignment(session, ctx, data)


@router.patch("/employee-assignments/{assignment_id}", response_model=AssignmentRead)
async def update_employee_assignment(
    assignment_id: str,
    data: AssignmentUpdate,
    ctx: RequestContext = Depends(require(P_ASSIGNMENT_UPDATE)),
    session: SessionDep = None,
):
    assignment = await service.get_assignment_owned(session, ctx, assignment_id)
    return await service.update_assignment(session, ctx, assignment, data)
