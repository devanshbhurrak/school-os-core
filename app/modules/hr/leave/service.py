"""Leave type, policy and application business logic."""
from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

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
from app.modules.academic.academic_years.guards import ensure_year_accepts_new_records
from app.modules.academic.models import AcademicYear
from app.modules.calendar import repository as calendar_repository
from app.modules.calendar import resolver as calendar_resolver
from app.modules.hr.common import (
    advisory_lock,
    find_academic_year_for_date,
    find_academic_year_for_range,
    school_local_today,
)
from app.modules.hr.employees import repository as employees_repository
from app.modules.hr.employees.models import Employee
from app.modules.hr.enums import EntityStatus, LeaveApplicationStatus
from app.modules.hr.leave import repository
from app.modules.hr.leave.models import LeaveApplication, LeavePolicy, LeaveType
from app.modules.hr.leave.schemas import (
    LeaveApplicationCreate,
    LeaveApplicationDecision,
    LeaveApplicationRead,
    LeaveApplicationUpdate,
    LeaveBalanceRead,
    LeavePolicyCreate,
    LeavePolicyRead,
    LeavePolicyUpdate,
    LeaveTypeCreate,
    LeaveTypeUpdate,
)
from app.modules.hr.permissions import (
    P_LEAVE_APPLICATION_APPROVE,
    P_LEAVE_APPLICATION_REJECT,
)
from app.modules.people.models import Person
from app.modules.platform_.audit.service import audit

_TYPE_AUDIT_FIELDS = ["code", "name", "requires_approval", "allow_half_day", "status"]
_POLICY_AUDIT_FIELDS = [
    "leave_type_id",
    "effective_from",
    "effective_to",
    "annual_entitlement_days",
    "max_carry_forward_days",
]
_APPLICATION_AUDIT_FIELDS = [
    "employee_id",
    "leave_type_id",
    "start_date",
    "end_date",
    "is_half_day",
    "total_days",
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
        if isinstance(value, (date, datetime)):
            data[field] = value.isoformat()
        elif isinstance(value, Decimal):
            data[field] = float(value)
        else:
            data[field] = value
    return data


def _is_reviewer(ctx: RequestContext) -> bool:
    return any(
        ctx.effective_scope_for(code) is not None
        for code in (
            P_LEAVE_APPLICATION_APPROVE.code,
            P_LEAVE_APPLICATION_REJECT.code,
        )
    )


async def _own_employee(session: AsyncSession, ctx: RequestContext) -> Employee | None:
    if ctx.person_id is None:
        return None
    stmt = select(Employee).where(
        Employee.school_id == ctx.school_id,
        Employee.person_id == ctx.person_id,
        Employee.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


# ---------------------------------------------------------------------------
# Leave types
# ---------------------------------------------------------------------------
async def list_types(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    search: str | None = None,
    status: str | None = None,
    include_archived: bool = False,
) -> CursorPage[LeaveType]:
    school_id = _require_school(ctx)
    return await repository.list_types(
        session,
        school_id,
        params,
        search=search,
        status=status,
        include_archived=include_archived,
    )


async def get_type_owned(
    session: AsyncSession, ctx: RequestContext, leave_type_id: str
) -> LeaveType:
    school_id = _require_school(ctx)
    leave_type = await repository.get_type(session, school_id, leave_type_id)
    if leave_type is None:
        raise NotFoundError("The leave type was not found.", code="LEAVE_TYPE_NOT_FOUND")
    return leave_type


async def create_type(
    session: AsyncSession, ctx: RequestContext, data: LeaveTypeCreate
) -> LeaveType:
    school_id = _require_school(ctx)
    if await repository.get_type_by_code(session, school_id, data.code):
        raise ConflictError(
            "A leave type with this code already exists.",
            code="LEAVE_TYPE_CODE_TAKEN",
            details={"code": data.code},
        )
    leave_type = LeaveType(
        school_id=school_id,
        organization_id=ctx.organization_id,
        code=data.code.strip(),
        name=data.name.strip(),
        description=data.description,
        requires_approval=data.requires_approval,
        allow_half_day=data.allow_half_day,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(leave_type)
    await session.flush()
    await audit(
        session,
        ctx,
        action="LEAVE_TYPE_CREATED",
        entity_type="leave_type",
        entity_id=leave_type.id,
        summary=f"Leave type {leave_type.code} created",
        after=_snapshot(leave_type, _TYPE_AUDIT_FIELDS),
    )
    return leave_type


async def update_type(
    session: AsyncSession,
    ctx: RequestContext,
    leave_type: LeaveType,
    data: LeaveTypeUpdate,
) -> LeaveType:
    if leave_type.version != data.version:
        raise StaleResourceError()
    if leave_type.status == EntityStatus.ARCHIVED.value or leave_type.archived_at is not None:
        raise ConflictError(
            "This leave type is archived and cannot be modified.",
            code="LEAVE_TYPE_ARCHIVED",
        )
    payload = data.model_dump(exclude_unset=True, exclude={"version"})
    if "code" in payload and payload["code"] is not None:
        payload["code"] = payload["code"].strip()
        other = await repository.get_type_by_code(
            session, leave_type.school_id, payload["code"]
        )
        if other is not None and other.id != leave_type.id:
            raise ConflictError(
                "A leave type with this code already exists.",
                code="LEAVE_TYPE_CODE_TAKEN",
            )
    if "name" in payload and payload["name"] is not None:
        payload["name"] = payload["name"].strip()
    before = _snapshot(leave_type, _TYPE_AUDIT_FIELDS)
    for field, value in payload.items():
        setattr(leave_type, field, value)
    leave_type.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="LEAVE_TYPE_UPDATED",
        entity_type="leave_type",
        entity_id=leave_type.id,
        summary=f"Leave type {leave_type.code} updated",
        before=before,
        after=_snapshot(leave_type, _TYPE_AUDIT_FIELDS),
    )
    return leave_type


async def archive_type(
    session: AsyncSession, ctx: RequestContext, leave_type: LeaveType, version: int
) -> LeaveType:
    if leave_type.version != version:
        raise StaleResourceError()
    if leave_type.archived_at is not None or leave_type.status == EntityStatus.ARCHIVED.value:
        raise ConflictError(
            "This leave type is already archived.", code="LEAVE_TYPE_ALREADY_ARCHIVED"
        )
    before = _snapshot(leave_type, _TYPE_AUDIT_FIELDS)
    leave_type.status = EntityStatus.ARCHIVED.value
    leave_type.archived_at = datetime.now(UTC)
    leave_type.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="LEAVE_TYPE_ARCHIVED",
        entity_type="leave_type",
        entity_id=leave_type.id,
        summary=f"Leave type {leave_type.code} archived",
        before=before,
        after=_snapshot(leave_type, _TYPE_AUDIT_FIELDS),
    )
    return leave_type


# ---------------------------------------------------------------------------
# Leave policies
# ---------------------------------------------------------------------------
async def _policy_reads(
    session: AsyncSession, policies: list[LeavePolicy]
) -> list[LeavePolicyRead]:
    if not policies:
        return []
    type_ids = {p.leave_type_id for p in policies}
    rows = (
        await session.scalars(select(LeaveType).where(LeaveType.id.in_(type_ids)))
    ).all()
    names = {t.id: t.name for t in rows}
    return [
        LeavePolicyRead(
            id=p.id,
            school_id=p.school_id,
            organization_id=p.organization_id,
            leave_type_id=p.leave_type_id,
            leave_type_name=names.get(p.leave_type_id),
            effective_from=p.effective_from,
            effective_to=p.effective_to,
            annual_entitlement_days=float(p.annual_entitlement_days),
            max_carry_forward_days=float(p.max_carry_forward_days),
            notes=p.notes,
            version=p.version,
            created_at=p.created_at,
            updated_at=p.updated_at,
        )
        for p in policies
    ]


async def list_policies(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    leave_type_id: str | None = None,
) -> CursorPage[LeavePolicyRead]:
    school_id = _require_school(ctx)
    page = await repository.list_policies(
        session, school_id, params, leave_type_id=leave_type_id
    )
    items = await _policy_reads(session, page.items)
    return CursorPage(items=items, next_cursor=page.next_cursor, has_more=page.has_more)


async def get_policy_owned(
    session: AsyncSession, ctx: RequestContext, policy_id: str
) -> LeavePolicy:
    school_id = _require_school(ctx)
    policy = await repository.get_policy(session, school_id, policy_id)
    if policy is None:
        raise NotFoundError("The leave policy was not found.", code="LEAVE_POLICY_NOT_FOUND")
    return policy


async def create_policy(
    session: AsyncSession, ctx: RequestContext, data: LeavePolicyCreate
) -> LeavePolicyRead:
    school_id = _require_school(ctx)
    leave_type = await repository.get_type(session, school_id, data.leave_type_id)
    if leave_type is None:
        raise NotFoundError("The leave type was not found.", code="LEAVE_TYPE_NOT_FOUND")
    if leave_type.status != EntityStatus.ACTIVE.value:
        raise ConflictError(
            "A policy cannot be added to an archived leave type.",
            code="LEAVE_TYPE_ARCHIVED",
        )
    if data.effective_to is not None and data.effective_to < data.effective_from:
        raise InvalidRequestError(
            "Effective end date must be on or after the effective start date.",
            code="LEAVE_POLICY_INVALID_DATES",
        )
    await advisory_lock(session, f"hr:leave_type:{data.leave_type_id}")
    if await repository.has_overlapping_policy(
        session,
        school_id,
        data.leave_type_id,
        data.effective_from,
        data.effective_to,
    ):
        raise ConflictError(
            "An overlapping leave policy already exists for this leave type.",
            code="LEAVE_POLICY_OVERLAP",
        )
    policy = LeavePolicy(
        school_id=school_id,
        organization_id=ctx.organization_id,
        leave_type_id=data.leave_type_id,
        effective_from=data.effective_from,
        effective_to=data.effective_to,
        annual_entitlement_days=Decimal(str(data.annual_entitlement_days)),
        max_carry_forward_days=Decimal(str(data.max_carry_forward_days)),
        notes=data.notes,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(policy)
    await session.flush()
    await audit(
        session,
        ctx,
        action="LEAVE_POLICY_CREATED",
        entity_type="leave_policy",
        entity_id=policy.id,
        summary=f"Leave policy for {leave_type.code} effective {policy.effective_from}",
        after=_snapshot(policy, _POLICY_AUDIT_FIELDS),
    )
    return (await _policy_reads(session, [policy]))[0]


async def update_policy(
    session: AsyncSession,
    ctx: RequestContext,
    policy: LeavePolicy,
    data: LeavePolicyUpdate,
) -> LeavePolicyRead:
    if policy.version != data.version:
        raise StaleResourceError()
    payload = data.model_dump(exclude_unset=True, exclude={"version"})
    new_effective_to = payload.get("effective_to", policy.effective_to)
    if new_effective_to is not None and new_effective_to < policy.effective_from:
        raise InvalidRequestError(
            "Effective end date must be on or after the effective start date.",
            code="LEAVE_POLICY_INVALID_DATES",
        )
    await advisory_lock(session, f"hr:leave_type:{policy.leave_type_id}")
    if await repository.has_overlapping_policy(
        session,
        policy.school_id,
        policy.leave_type_id,
        policy.effective_from,
        new_effective_to,
        exclude_id=policy.id,
    ):
        raise ConflictError(
            "An overlapping leave policy already exists for this leave type.",
            code="LEAVE_POLICY_OVERLAP",
        )
    before = _snapshot(policy, _POLICY_AUDIT_FIELDS)
    if "effective_to" in payload:
        policy.effective_to = payload["effective_to"]
    if "annual_entitlement_days" in payload and payload["annual_entitlement_days"] is not None:
        policy.annual_entitlement_days = Decimal(str(payload["annual_entitlement_days"]))
    if "max_carry_forward_days" in payload and payload["max_carry_forward_days"] is not None:
        policy.max_carry_forward_days = Decimal(str(payload["max_carry_forward_days"]))
    if "notes" in payload:
        policy.notes = payload["notes"]
    policy.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="LEAVE_POLICY_UPDATED",
        entity_type="leave_policy",
        entity_id=policy.id,
        summary="Leave policy updated",
        before=before,
        after=_snapshot(policy, _POLICY_AUDIT_FIELDS),
    )
    return (await _policy_reads(session, [policy]))[0]


async def read_policy(
    session: AsyncSession, ctx: RequestContext, policy_id: str
) -> LeavePolicyRead:
    policy = await get_policy_owned(session, ctx, policy_id)
    return (await _policy_reads(session, [policy]))[0]


# ---------------------------------------------------------------------------
# Leave application helpers
# ---------------------------------------------------------------------------
async def _calculate_total_days(
    session: AsyncSession,
    school_id: str,
    academic_year_id: str,
    start_date: date,
    end_date: date,
    is_half_day: bool,
) -> Decimal:
    resolution = await calendar_resolver.resolve_range(
        session, school_id, academic_year_id, start_date, end_date
    )
    if is_half_day:
        day = resolution.days[0]
        if not day.is_working_day:
            raise InvalidRequestError(
                "A half-day leave must be on a working day.",
                code="LEAVE_NO_WORKING_DAYS",
            )
        return Decimal("0.5")
    working_days = sum(1 for day in resolution.days if day.is_working_day)
    if working_days == 0:
        raise InvalidRequestError(
            "The selected date range contains no working days.",
            code="LEAVE_NO_WORKING_DAYS",
        )
    return Decimal(working_days)


async def _application_reads(
    session: AsyncSession, applications: list[LeaveApplication]
) -> list[LeaveApplicationRead]:
    if not applications:
        return []
    employee_ids = {a.employee_id for a in applications}
    type_ids = {a.leave_type_id for a in applications}
    emp_rows = (
        await session.execute(
            select(Employee.id, Employee.employee_code, Person.first_name, Person.last_name)
            .join(Person, Employee.person_id == Person.id)
            .where(Employee.id.in_(employee_ids))
        )
    ).all()
    employees = {
        emp_id: (code, " ".join(filter(None, [first, last])))
        for emp_id, code, first, last in emp_rows
    }
    type_rows = (
        await session.scalars(select(LeaveType).where(LeaveType.id.in_(type_ids)))
    ).all()
    type_names = {t.id: t.name for t in type_rows}
    reads = []
    for app in applications:
        emp = employees.get(app.employee_id)
        reads.append(
            LeaveApplicationRead(
                id=app.id,
                school_id=app.school_id,
                organization_id=app.organization_id,
                employee_id=app.employee_id,
                employee_name=emp[1] if emp else None,
                employee_code=emp[0] if emp else None,
                leave_type_id=app.leave_type_id,
                leave_type_name=type_names.get(app.leave_type_id),
                academic_year_id=app.academic_year_id,
                start_date=app.start_date,
                end_date=app.end_date,
                is_half_day=app.is_half_day,
                total_days=float(app.total_days),
                reason=app.reason,
                status=app.status,
                applied_by_user_id=app.applied_by_user_id,
                decided_by_user_id=app.decided_by_user_id,
                decided_at=app.decided_at,
                decision_note=app.decision_note,
                version=app.version,
                created_at=app.created_at,
                updated_at=app.updated_at,
            )
        )
    return reads


def _validate_leave_dates(start_date: date, end_date: date, is_half_day: bool) -> None:
    if end_date < start_date:
        raise InvalidRequestError(
            "Leave end date must be on or after the start date.",
            code="LEAVE_INVALID_DATES",
        )
    if is_half_day and start_date != end_date:
        raise InvalidRequestError(
            "A half-day leave must start and end on the same date.",
            code="LEAVE_INVALID_DATES",
        )


async def _check_balance_for_new(
    session: AsyncSession,
    *,
    school_id: str,
    employee_id: str,
    leave_type_id: str,
    academic_year: AcademicYear,
    total_days: Decimal,
    policy: LeavePolicy,
    exclude_id: str | None = None,
) -> None:
    used = await repository.sum_days(
        session,
        school_id,
        employee_id,
        leave_type_id,
        academic_year.start_date,
        academic_year.end_date,
        exclude_id=exclude_id,
    )
    if used + total_days > policy.annual_entitlement_days:
        raise ConflictError(
            "This leave request exceeds the available leave balance.",
            code="LEAVE_BALANCE_EXCEEDED",
            details={
                "entitlement_days": float(policy.annual_entitlement_days),
                "used_or_pending_days": float(used),
                "requested_days": float(total_days),
            },
        )


async def _check_access(
    session: AsyncSession, ctx: RequestContext, application: LeaveApplication
) -> None:
    if _is_reviewer(ctx):
        return
    own = await _own_employee(session, ctx)
    if own is None or own.id != application.employee_id:
        raise NotFoundError(
            "The leave application was not found.",
            code="LEAVE_APPLICATION_NOT_FOUND",
        )


# ---------------------------------------------------------------------------
# Leave applications
# ---------------------------------------------------------------------------
async def list_applications(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    employee_id: str | None = None,
    status: str | None = None,
    leave_type_id: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
) -> CursorPage[LeaveApplicationRead]:
    school_id = _require_school(ctx)
    if not _is_reviewer(ctx):
        own = await _own_employee(session, ctx)
        if own is None:
            return CursorPage(items=[], next_cursor=None, has_more=False)
        if employee_id and employee_id != own.id:
            raise ForbiddenError(
                "You can only view your own leave applications.",
                code="LEAVE_SCOPE_FORBIDDEN",
            )
        employee_id = own.id
    page = await repository.list_applications(
        session,
        school_id,
        params,
        employee_id=employee_id,
        status=status,
        leave_type_id=leave_type_id,
        from_date=from_date,
        to_date=to_date,
    )
    items = await _application_reads(session, page.items)
    return CursorPage(items=items, next_cursor=page.next_cursor, has_more=page.has_more)


async def get_application_owned(
    session: AsyncSession, ctx: RequestContext, application_id: str
) -> LeaveApplication:
    school_id = _require_school(ctx)
    application = await repository.get_application(session, school_id, application_id)
    if application is None:
        raise NotFoundError(
            "The leave application was not found.",
            code="LEAVE_APPLICATION_NOT_FOUND",
        )
    await _check_access(session, ctx, application)
    return application


async def read_application(
    session: AsyncSession, ctx: RequestContext, application_id: str
) -> LeaveApplicationRead:
    application = await get_application_owned(session, ctx, application_id)
    return (await _application_reads(session, [application]))[0]


async def create_application(
    session: AsyncSession, ctx: RequestContext, data: LeaveApplicationCreate
) -> LeaveApplicationRead:
    school_id = _require_school(ctx)
    if not _is_reviewer(ctx):
        own = await _own_employee(session, ctx)
        if own is None or own.id != data.employee_id:
            raise ForbiddenError(
                "You can only apply for your own leave.",
                code="LEAVE_SCOPE_FORBIDDEN",
            )
    employee = await employees_repository.get_employee(
        session, school_id, data.employee_id
    )
    if employee is None:
        raise NotFoundError("The employee was not found.", code="EMPLOYEE_NOT_FOUND")
    if employee.archived_at is not None:
        raise ConflictError(
            "Leave cannot be applied for an archived employee.",
            code="EMPLOYEE_ARCHIVED",
        )
    leave_type = await repository.get_type(session, school_id, data.leave_type_id)
    if leave_type is None:
        raise NotFoundError("The leave type was not found.", code="LEAVE_TYPE_NOT_FOUND")
    if leave_type.status != EntityStatus.ACTIVE.value:
        raise ConflictError(
            "This leave type is archived and cannot be used.", code="LEAVE_TYPE_ARCHIVED"
        )
    if data.is_half_day and not leave_type.allow_half_day:
        raise InvalidRequestError(
            "Half-day leave is not allowed for this leave type.",
            code="LEAVE_HALF_DAY_NOT_ALLOWED",
        )
    _validate_leave_dates(data.start_date, data.end_date, data.is_half_day)

    await calendar_repository.lock_school_calendar_writes(session, school_id)
    academic_year = await find_academic_year_for_range(
        session, school_id, data.start_date, data.end_date
    )
    await ensure_year_accepts_new_records(session, school_id, academic_year.id)
    policy = await repository.get_effective_policy(
        session, school_id, data.leave_type_id, data.start_date
    )
    if policy is None:
        raise ConflictError(
            "No leave policy is effective for this leave type on the requested date.",
            code="LEAVE_POLICY_NOT_FOUND",
        )
    total_days = await _calculate_total_days(
        session,
        school_id,
        academic_year.id,
        data.start_date,
        data.end_date,
        data.is_half_day,
    )

    await advisory_lock(session, f"hr:employee:{employee.id}")
    if await repository.has_overlapping_application(
        session, school_id, employee.id, data.start_date, data.end_date
    ):
        raise ConflictError(
            "An active leave application already exists for part of this date range.",
            code="LEAVE_OVERLAP",
        )
    await _check_balance_for_new(
        session,
        school_id=school_id,
        employee_id=employee.id,
        leave_type_id=data.leave_type_id,
        academic_year=academic_year,
        total_days=total_days,
        policy=policy,
    )

    status = (
        LeaveApplicationStatus.PENDING.value
        if leave_type.requires_approval
        else LeaveApplicationStatus.APPROVED.value
    )
    application = LeaveApplication(
        school_id=school_id,
        organization_id=ctx.organization_id,
        employee_id=employee.id,
        leave_type_id=data.leave_type_id,
        academic_year_id=academic_year.id,
        start_date=data.start_date,
        end_date=data.end_date,
        is_half_day=data.is_half_day,
        total_days=total_days,
        reason=data.reason.strip(),
        status=status,
        applied_by_user_id=ctx.user_id,
        decided_at=datetime.now(UTC) if status == LeaveApplicationStatus.APPROVED.value else None,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(application)
    await session.flush()
    await audit(
        session,
        ctx,
        action="LEAVE_APPLICATION_CREATED",
        entity_type="leave_application",
        entity_id=application.id,
        summary=f"Leave application created for {data.start_date} to {data.end_date}",
        after=_snapshot(application, _APPLICATION_AUDIT_FIELDS),
    )
    return (await _application_reads(session, [application]))[0]


async def update_application(
    session: AsyncSession,
    ctx: RequestContext,
    application: LeaveApplication,
    data: LeaveApplicationUpdate,
) -> LeaveApplicationRead:
    if application.version != data.version:
        raise StaleResourceError()
    if application.status != LeaveApplicationStatus.PENDING.value:
        raise ConflictError(
            "Only pending leave applications can be edited.",
            code="LEAVE_APPLICATION_NOT_EDITABLE",
        )
    payload = data.model_dump(exclude_unset=True, exclude={"version"})
    leave_type_id = payload.get("leave_type_id") or application.leave_type_id
    start_date = payload.get("start_date") or application.start_date
    end_date = payload.get("end_date") or application.end_date
    is_half_day = (
        payload["is_half_day"]
        if "is_half_day" in payload and payload["is_half_day"] is not None
        else application.is_half_day
    )
    reason = (payload.get("reason") or application.reason).strip()
    leave_type = await repository.get_type(session, application.school_id, leave_type_id)
    if leave_type is None:
        raise NotFoundError("The leave type was not found.", code="LEAVE_TYPE_NOT_FOUND")
    if leave_type.status != EntityStatus.ACTIVE.value:
        raise ConflictError("This leave type is archived.", code="LEAVE_TYPE_ARCHIVED")
    if is_half_day and not leave_type.allow_half_day:
        raise InvalidRequestError(
            "Half-day leave is not allowed for this leave type.",
            code="LEAVE_HALF_DAY_NOT_ALLOWED",
        )
    _validate_leave_dates(start_date, end_date, is_half_day)
    academic_year = await find_academic_year_for_range(
        session, application.school_id, start_date, end_date
    )
    if academic_year.id != application.academic_year_id:
        raise InvalidRequestError(
            "A leave application cannot be moved to a different academic year.",
            code="LEAVE_INVALID_DATES",
        )
    policy = await repository.get_effective_policy(
        session, application.school_id, leave_type_id, start_date
    )
    if policy is None:
        raise ConflictError(
            "No leave policy is effective for this leave type on the requested date.",
            code="LEAVE_POLICY_NOT_FOUND",
        )
    total_days = await _calculate_total_days(
        session,
        application.school_id,
        academic_year.id,
        start_date,
        end_date,
        is_half_day,
    )
    await advisory_lock(session, f"hr:employee:{application.employee_id}")
    if await repository.has_overlapping_application(
        session,
        application.school_id,
        application.employee_id,
        start_date,
        end_date,
        exclude_id=application.id,
    ):
        raise ConflictError(
            "An active leave application already exists for part of this date range.",
            code="LEAVE_OVERLAP",
        )
    await _check_balance_for_new(
        session,
        school_id=application.school_id,
        employee_id=application.employee_id,
        leave_type_id=leave_type_id,
        academic_year=academic_year,
        total_days=total_days,
        policy=policy,
        exclude_id=application.id,
    )
    before = _snapshot(application, _APPLICATION_AUDIT_FIELDS)
    application.leave_type_id = leave_type_id
    application.start_date = start_date
    application.end_date = end_date
    application.is_half_day = is_half_day
    application.total_days = total_days
    application.reason = reason
    application.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="LEAVE_APPLICATION_UPDATED",
        entity_type="leave_application",
        entity_id=application.id,
        summary="Leave application updated",
        before=before,
        after=_snapshot(application, _APPLICATION_AUDIT_FIELDS),
    )
    return (await _application_reads(session, [application]))[0]


async def approve_application(
    session: AsyncSession,
    ctx: RequestContext,
    application: LeaveApplication,
    data: LeaveApplicationDecision,
) -> LeaveApplicationRead:
    if application.version != data.version:
        raise StaleResourceError()
    if application.status != LeaveApplicationStatus.PENDING.value:
        raise ConflictError(
            "Only pending leave applications can be approved.",
            code="LEAVE_APPLICATION_NOT_PENDING",
        )
    if application.applied_by_user_id == ctx.user_id:
        raise ForbiddenError(
            "You cannot approve your own leave application.",
            code="LEAVE_SELF_APPROVAL_FORBIDDEN",
        )
    employee = await employees_repository.get_employee(
        session, application.school_id, application.employee_id
    )
    if employee is not None and ctx.person_id and employee.person_id == ctx.person_id:
        raise ForbiddenError(
            "You cannot approve your own leave application.",
            code="LEAVE_SELF_APPROVAL_FORBIDDEN",
        )
    academic_year = await session.scalar(
        select(AcademicYear).where(
            AcademicYear.id == application.academic_year_id,
            AcademicYear.school_id == application.school_id,
        )
    )
    if academic_year is not None:
        policy = await repository.get_effective_policy(
            session,
            application.school_id,
            application.leave_type_id,
            application.start_date,
        )
        if policy is None:
            raise ConflictError(
                "No leave policy is effective for this leave type on the requested date.",
                code="LEAVE_POLICY_NOT_FOUND",
            )
        approved_other = await repository.sum_days(
            session,
            application.school_id,
            application.employee_id,
            application.leave_type_id,
            academic_year.start_date,
            academic_year.end_date,
            status=LeaveApplicationStatus.APPROVED.value,
            exclude_id=application.id,
        )
        if approved_other + application.total_days > policy.annual_entitlement_days:
            raise ConflictError(
                "Approving this request would exceed the available leave balance.",
                code="LEAVE_BALANCE_EXCEEDED",
            )
    before = _snapshot(application, _APPLICATION_AUDIT_FIELDS)
    application.status = LeaveApplicationStatus.APPROVED.value
    application.decided_by_user_id = ctx.user_id
    application.decided_at = datetime.now(UTC)
    application.decision_note = data.decision_note
    application.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="LEAVE_APPLICATION_APPROVED",
        entity_type="leave_application",
        entity_id=application.id,
        summary="Leave application approved",
        before=before,
        after=_snapshot(application, _APPLICATION_AUDIT_FIELDS),
    )
    return (await _application_reads(session, [application]))[0]


async def reject_application(
    session: AsyncSession,
    ctx: RequestContext,
    application: LeaveApplication,
    data: LeaveApplicationDecision,
) -> LeaveApplicationRead:
    if application.version != data.version:
        raise StaleResourceError()
    if application.status != LeaveApplicationStatus.PENDING.value:
        raise ConflictError(
            "Only pending leave applications can be rejected.",
            code="LEAVE_APPLICATION_NOT_PENDING",
        )
    before = _snapshot(application, _APPLICATION_AUDIT_FIELDS)
    application.status = LeaveApplicationStatus.REJECTED.value
    application.decided_by_user_id = ctx.user_id
    application.decided_at = datetime.now(UTC)
    application.decision_note = data.decision_note
    application.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="LEAVE_APPLICATION_REJECTED",
        entity_type="leave_application",
        entity_id=application.id,
        summary="Leave application rejected",
        before=before,
        after=_snapshot(application, _APPLICATION_AUDIT_FIELDS),
    )
    return (await _application_reads(session, [application]))[0]


async def cancel_application(
    session: AsyncSession,
    ctx: RequestContext,
    application: LeaveApplication,
    data: LeaveApplicationDecision,
) -> LeaveApplicationRead:
    if application.version != data.version:
        raise StaleResourceError()
    if application.status not in (
        LeaveApplicationStatus.PENDING.value,
        LeaveApplicationStatus.APPROVED.value,
    ):
        raise ConflictError(
            "Only pending or approved leave applications can be cancelled.",
            code="LEAVE_APPLICATION_NOT_CANCELLABLE",
        )
    before = _snapshot(application, _APPLICATION_AUDIT_FIELDS)
    application.status = LeaveApplicationStatus.CANCELLED.value
    application.decided_by_user_id = (
        application.decided_by_user_id or ctx.user_id
    )
    application.decision_note = data.decision_note or application.decision_note
    application.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="LEAVE_APPLICATION_CANCELLED",
        entity_type="leave_application",
        entity_id=application.id,
        summary="Leave application cancelled",
        before=before,
        after=_snapshot(application, _APPLICATION_AUDIT_FIELDS),
    )
    return (await _application_reads(session, [application]))[0]


async def withdraw_application(
    session: AsyncSession,
    ctx: RequestContext,
    application: LeaveApplication,
    data: LeaveApplicationDecision,
) -> LeaveApplicationRead:
    if application.version != data.version:
        raise StaleResourceError()
    if application.status != LeaveApplicationStatus.PENDING.value:
        raise ConflictError(
            "Only pending leave applications can be withdrawn.",
            code="LEAVE_APPLICATION_NOT_WITHDRAWABLE",
        )
    before = _snapshot(application, _APPLICATION_AUDIT_FIELDS)
    application.status = LeaveApplicationStatus.WITHDRAWN.value
    application.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="LEAVE_APPLICATION_WITHDRAWN",
        entity_type="leave_application",
        entity_id=application.id,
        summary="Leave application withdrawn",
        before=before,
        after=_snapshot(application, _APPLICATION_AUDIT_FIELDS),
    )
    return (await _application_reads(session, [application]))[0]


# ---------------------------------------------------------------------------
# Leave balances
# ---------------------------------------------------------------------------
async def read_balances(
    session: AsyncSession,
    ctx: RequestContext,
    employee_id: str,
    *,
    academic_year_id: str | None = None,
) -> list[LeaveBalanceRead]:
    school_id = _require_school(ctx)
    if not _is_reviewer(ctx):
        own = await _own_employee(session, ctx)
        if own is None or own.id != employee_id:
            raise ForbiddenError(
                "You can only view your own leave balance.",
                code="LEAVE_SCOPE_FORBIDDEN",
            )
    employee = await employees_repository.get_employee(session, school_id, employee_id)
    if employee is None:
        raise NotFoundError("The employee was not found.", code="EMPLOYEE_NOT_FOUND")
    if academic_year_id:
        academic_year = await session.scalar(
            select(AcademicYear).where(
                AcademicYear.id == academic_year_id,
                AcademicYear.school_id == school_id,
                AcademicYear.deleted_at.is_(None),
            )
        )
        if academic_year is None:
            raise NotFoundError(
                "The academic year was not found.", code="ACADEMIC_YEAR_NOT_FOUND"
            )
    else:
        today = await school_local_today(session, school_id)
        try:
            academic_year = await find_academic_year_for_date(session, school_id, today)
        except InvalidRequestError:
            academic_year = await session.scalar(
                select(AcademicYear)
                .where(
                    AcademicYear.school_id == school_id,
                    AcademicYear.deleted_at.is_(None),
                )
                .order_by(AcademicYear.start_date.desc())
                .limit(1)
            )
            if academic_year is None:
                raise NotFoundError(
                    "The academic year was not found.", code="ACADEMIC_YEAR_NOT_FOUND"
                ) from None

    types = (
        await session.scalars(
            select(LeaveType)
            .where(
                LeaveType.school_id == school_id,
                LeaveType.status == EntityStatus.ACTIVE.value,
                LeaveType.deleted_at.is_(None),
            )
            .order_by(LeaveType.name)
        )
    ).all()
    balances: list[LeaveBalanceRead] = []
    for leave_type in types:
        policy = await repository.get_effective_policy(
            session, school_id, leave_type.id, academic_year.end_date
        )
        if policy is None:
            policy = await repository.get_effective_policy(
                session, school_id, leave_type.id, academic_year.start_date
            )
        if policy is None:
            continue
        approved = await repository.sum_days(
            session,
            school_id,
            employee_id,
            leave_type.id,
            academic_year.start_date,
            academic_year.end_date,
            status=LeaveApplicationStatus.APPROVED.value,
        )
        pending = await repository.sum_days(
            session,
            school_id,
            employee_id,
            leave_type.id,
            academic_year.start_date,
            academic_year.end_date,
            status=LeaveApplicationStatus.PENDING.value,
        )
        entitlement = float(policy.annual_entitlement_days)
        balances.append(
            LeaveBalanceRead(
                employee_id=employee_id,
                academic_year_id=academic_year.id,
                leave_type_id=leave_type.id,
                leave_type_name=leave_type.name,
                entitlement_days=entitlement,
                approved_days=float(approved),
                pending_days=float(pending),
                available_days=max(entitlement - float(approved), 0.0),
                policy_effective_from=policy.effective_from,
            )
        )
    return balances
