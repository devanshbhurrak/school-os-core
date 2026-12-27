"""Staff attendance business logic with school-calendar integration."""
from __future__ import annotations

from datetime import UTC, date, datetime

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
from app.modules.calendar import repository as calendar_repository
from app.modules.calendar import resolver as calendar_resolver
from app.modules.hr.attendance import repository
from app.modules.hr.attendance.models import (
    StaffAttendanceCorrection,
    StaffAttendanceRecord,
)
from app.modules.hr.attendance.schemas import (
    CorrectionCreate,
    CorrectionDecision,
    CorrectionRead,
    StaffAttendanceCreate,
    StaffAttendanceRead,
    StaffAttendanceUpdate,
)
from app.modules.hr.common import find_academic_year_for_date
from app.modules.hr.employees import repository as employees_repository
from app.modules.platform_.audit.service import audit

_RECORD_AUDIT_FIELDS = [
    "employee_id",
    "attendance_date",
    "academic_year_id",
    "status",
    "check_in_at",
    "check_out_at",
]
_CORRECTION_AUDIT_FIELDS = [
    "attendance_record_id",
    "requested_status",
    "status",
    "reason",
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
        else:
            data[field] = value
    return data


def _validate_times(
    check_in_at: datetime | None, check_out_at: datetime | None, *, code: str
) -> None:
    if check_in_at and check_out_at and check_out_at < check_in_at:
        raise InvalidRequestError(
            "Check-out time must be on or after check-in time.", code=code
        )


async def _record_reads(
    session: AsyncSession, records: list[StaffAttendanceRecord]
) -> list[StaffAttendanceRead]:
    if not records:
        return []
    names = await employees_repository.get_employee_names(
        session, list({r.employee_id for r in records})
    )
    reads = []
    for record in records:
        reads.append(
            StaffAttendanceRead(
                id=record.id,
                school_id=record.school_id,
                organization_id=record.organization_id,
                employee_id=record.employee_id,
                employee_name=names.get(record.employee_id),
                academic_year_id=record.academic_year_id,
                attendance_date=record.attendance_date,
                status=record.status,
                check_in_at=record.check_in_at,
                check_out_at=record.check_out_at,
                notes=record.notes,
                version=record.version,
                created_at=record.created_at,
                updated_at=record.updated_at,
            )
        )
    return reads


async def _correction_reads(
    session: AsyncSession, corrections: list[StaffAttendanceCorrection]
) -> list[CorrectionRead]:
    if not corrections:
        return []
    record_ids = [c.attendance_record_id for c in corrections]
    from sqlalchemy import select

    records = list(
        (
            await session.scalars(
                select(StaffAttendanceRecord).where(
                    StaffAttendanceRecord.id.in_(record_ids)
                )
            )
        ).all()
    )
    records_by_id = {r.id: r for r in records}
    names = await employees_repository.get_employee_names(
        session, list({r.employee_id for r in records})
    )
    reads = []
    for correction in corrections:
        record = records_by_id.get(correction.attendance_record_id)
        reads.append(
            CorrectionRead(
                id=correction.id,
                school_id=correction.school_id,
                organization_id=correction.organization_id,
                attendance_record_id=correction.attendance_record_id,
                employee_id=record.employee_id if record else None,
                employee_name=names.get(record.employee_id) if record else None,
                attendance_date=record.attendance_date if record else None,
                current_status=record.status if record else None,
                requested_status=correction.requested_status,
                requested_check_in_at=correction.requested_check_in_at,
                requested_check_out_at=correction.requested_check_out_at,
                requested_notes=correction.requested_notes,
                reason=correction.reason,
                status=correction.status,
                requested_by_user_id=correction.requested_by_user_id,
                reviewed_by_user_id=correction.reviewed_by_user_id,
                reviewed_at=correction.reviewed_at,
                decision_note=correction.decision_note,
                version=correction.version,
                created_at=correction.created_at,
                updated_at=correction.updated_at,
            )
        )
    return reads


async def list_records(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    employee_id: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    status: str | None = None,
    department_id: str | None = None,
) -> CursorPage[StaffAttendanceRead]:
    school_id = _require_school(ctx)
    if from_date and to_date and to_date < from_date:
        raise InvalidRequestError(
            "The end date must be on or after the start date.",
            code="STAFF_ATTENDANCE_INVALID_DATE_RANGE",
        )
    page = await repository.list_records(
        session,
        school_id,
        params,
        employee_id=employee_id,
        from_date=from_date,
        to_date=to_date,
        status=status,
        department_id=department_id,
    )
    items = await _record_reads(session, page.items)
    return CursorPage(items=items, next_cursor=page.next_cursor, has_more=page.has_more)


async def get_record_owned(
    session: AsyncSession,
    ctx: RequestContext,
    record_id: str,
    *,
    for_update: bool = False,
) -> StaffAttendanceRecord:
    school_id = _require_school(ctx)
    record = await repository.get_record(
        session, school_id, record_id, for_update=for_update
    )
    if record is None:
        raise NotFoundError(
            "The staff attendance record was not found.",
            code="STAFF_ATTENDANCE_NOT_FOUND",
        )
    return record


async def read_record(
    session: AsyncSession, ctx: RequestContext, record_id: str
) -> StaffAttendanceRead:
    record = await get_record_owned(session, ctx, record_id)
    return (await _record_reads(session, [record]))[0]


async def create_record(
    session: AsyncSession, ctx: RequestContext, data: StaffAttendanceCreate
) -> StaffAttendanceRead:
    school_id = _require_school(ctx)
    employee = await employees_repository.get_employee(
        session, school_id, data.employee_id
    )
    if employee is None:
        raise NotFoundError("The employee was not found.", code="EMPLOYEE_NOT_FOUND")
    if employee.archived_at is not None:
        raise ConflictError(
            "Attendance cannot be recorded for an archived employee.",
            code="EMPLOYEE_ARCHIVED",
        )
    if data.attendance_date < employee.employment_start_date:
        raise InvalidRequestError(
            "Attendance date is before the employee's employment start date.",
            code="STAFF_ATTENDANCE_OUTSIDE_EMPLOYMENT",
        )
    if (
        employee.employment_end_date is not None
        and data.attendance_date > employee.employment_end_date
    ):
        raise InvalidRequestError(
            "Attendance date is after the employee's employment end date.",
            code="STAFF_ATTENDANCE_OUTSIDE_EMPLOYMENT",
        )
    _validate_times(
        data.check_in_at, data.check_out_at, code="STAFF_ATTENDANCE_INVALID_TIMES"
    )

    await calendar_repository.lock_school_calendar_writes(session, school_id)
    year = await find_academic_year_for_date(
        session, school_id, data.attendance_date
    )
    await ensure_year_accepts_new_records(session, school_id, year.id)
    day = await calendar_resolver.resolve_date(
        session, school_id, year.id, data.attendance_date
    )
    if not day.is_working_day:
        raise ConflictError(
            f"{data.attendance_date} is a non-working day "
            f"({day.exception_name or 'calendar non-working day'}). "
            "Staff attendance cannot be recorded on a non-working day.",
            code="STAFF_ATTENDANCE_NON_WORKING_DAY",
            details={
                "attendance_date": str(data.attendance_date),
                "classification": day.classification.value,
                "calendar_source": day.source.value,
                "exception_name": day.exception_name,
            },
        )

    existing = await repository.get_record_by_employee_date(
        session, school_id, data.employee_id, data.attendance_date
    )
    if existing is not None:
        raise ConflictError(
            "A staff attendance record already exists for this employee and date.",
            code="STAFF_ATTENDANCE_ALREADY_EXISTS",
            details={
                "employee_id": data.employee_id,
                "attendance_date": str(data.attendance_date),
            },
        )

    record = StaffAttendanceRecord(
        school_id=school_id,
        organization_id=ctx.organization_id,
        employee_id=data.employee_id,
        academic_year_id=year.id,
        attendance_date=data.attendance_date,
        status=data.status.value,
        check_in_at=data.check_in_at,
        check_out_at=data.check_out_at,
        notes=data.notes,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(record)
    try:
        await session.flush()
    except Exception as exc:
        from sqlalchemy.exc import IntegrityError as _IntegrityError

        if isinstance(exc, _IntegrityError) and "uq_staff_attendance_school_employee_date" in str(
            exc.orig or exc
        ):
            raise ConflictError(
                "A staff attendance record already exists for this employee and date.",
                code="STAFF_ATTENDANCE_ALREADY_EXISTS",
            ) from exc
        raise
    await audit(
        session,
        ctx,
        action="STAFF_ATTENDANCE_CREATED",
        entity_type="staff_attendance_record",
        entity_id=record.id,
        summary=f"Staff attendance recorded for {data.attendance_date}",
        after=_snapshot(record, _RECORD_AUDIT_FIELDS),
    )
    return (await _record_reads(session, [record]))[0]


async def update_record(
    session: AsyncSession,
    ctx: RequestContext,
    record: StaffAttendanceRecord,
    data: StaffAttendanceUpdate,
) -> StaffAttendanceRead:
    if record.version != data.version:
        raise StaleResourceError()
    payload = data.model_dump(exclude_unset=True, exclude={"version"})
    new_in = payload.get("check_in_at", record.check_in_at)
    new_out = payload.get("check_out_at", record.check_out_at)
    _validate_times(new_in, new_out, code="STAFF_ATTENDANCE_INVALID_TIMES")
    before = _snapshot(record, _RECORD_AUDIT_FIELDS)
    if "status" in payload and payload["status"] is not None:
        status_value = payload["status"]
        record.status = status_value.value if hasattr(status_value, "value") else status_value
    if "check_in_at" in payload:
        record.check_in_at = payload["check_in_at"]
    if "check_out_at" in payload:
        record.check_out_at = payload["check_out_at"]
    if "notes" in payload:
        record.notes = payload["notes"]
    record.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="STAFF_ATTENDANCE_UPDATED",
        entity_type="staff_attendance_record",
        entity_id=record.id,
        summary="Staff attendance record updated",
        before=before,
        after=_snapshot(record, _RECORD_AUDIT_FIELDS),
    )
    return (await _record_reads(session, [record]))[0]


# ---------------------------------------------------------------------------
# Corrections
# ---------------------------------------------------------------------------
async def list_corrections(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    status: str | None = None,
    record_id: str | None = None,
) -> CursorPage[CorrectionRead]:
    school_id = _require_school(ctx)
    page = await repository.list_corrections(
        session, school_id, params, status=status, record_id=record_id
    )
    items = await _correction_reads(session, page.items)
    return CursorPage(items=items, next_cursor=page.next_cursor, has_more=page.has_more)


async def get_correction_owned(
    session: AsyncSession,
    ctx: RequestContext,
    correction_id: str,
    *,
    for_update: bool = False,
) -> StaffAttendanceCorrection:
    school_id = _require_school(ctx)
    correction = await repository.get_correction(
        session, school_id, correction_id, for_update=for_update
    )
    if correction is None:
        raise NotFoundError(
            "The staff attendance correction was not found.",
            code="STAFF_ATTENDANCE_CORRECTION_NOT_FOUND",
        )
    return correction


async def create_correction(
    session: AsyncSession,
    ctx: RequestContext,
    record: StaffAttendanceRecord,
    data: CorrectionCreate,
) -> CorrectionRead:
    _validate_times(
        data.requested_check_in_at,
        data.requested_check_out_at,
        code="STAFF_ATTENDANCE_INVALID_TIMES",
    )
    pending = await repository.get_pending_correction(
        session, record.school_id, record.id
    )
    if pending is not None:
        raise ConflictError(
            "This attendance record already has a pending correction request.",
            code="STAFF_ATTENDANCE_CORRECTION_PENDING",
        )
    correction = StaffAttendanceCorrection(
        school_id=record.school_id,
        organization_id=ctx.organization_id,
        attendance_record_id=record.id,
        requested_status=data.requested_status.value,
        requested_check_in_at=data.requested_check_in_at,
        requested_check_out_at=data.requested_check_out_at,
        requested_notes=data.requested_notes,
        reason=data.reason.strip(),
        requested_by_user_id=ctx.user_id,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(correction)
    await session.flush()
    await audit(
        session,
        ctx,
        action="STAFF_ATTENDANCE_CORRECTION_CREATED",
        entity_type="staff_attendance_correction",
        entity_id=correction.id,
        summary="Staff attendance correction requested",
        after=_snapshot(correction, _CORRECTION_AUDIT_FIELDS),
    )
    return (await _correction_reads(session, [correction]))[0]


async def approve_correction(
    session: AsyncSession,
    ctx: RequestContext,
    correction: StaffAttendanceCorrection,
    data: CorrectionDecision,
) -> CorrectionRead:
    if correction.version != data.version:
        raise StaleResourceError()
    if correction.status != "PENDING":
        raise ConflictError(
            "Only pending corrections can be approved.",
            code="STAFF_ATTENDANCE_CORRECTION_NOT_PENDING",
        )
    if correction.requested_by_user_id and correction.requested_by_user_id == ctx.user_id:
        raise ForbiddenError(
            "You cannot approve your own attendance correction request.",
            code="STAFF_ATTENDANCE_SELF_REVIEW_FORBIDDEN",
        )
    _validate_times(
        correction.requested_check_in_at,
        correction.requested_check_out_at,
        code="STAFF_ATTENDANCE_INVALID_TIMES",
    )
    record = await repository.get_record(
        session, correction.school_id, correction.attendance_record_id, for_update=True
    )
    if record is None:
        raise NotFoundError(
            "The staff attendance record was not found.",
            code="STAFF_ATTENDANCE_NOT_FOUND",
        )
    before = _snapshot(record, _RECORD_AUDIT_FIELDS)
    record.status = correction.requested_status
    record.check_in_at = correction.requested_check_in_at
    record.check_out_at = correction.requested_check_out_at
    record.notes = correction.requested_notes
    record.updated_by_id = ctx.user_id
    correction.status = "APPROVED"
    correction.reviewed_by_user_id = ctx.user_id
    correction.reviewed_at = datetime.now(UTC)
    correction.decision_note = data.decision_note
    correction.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="STAFF_ATTENDANCE_CORRECTION_APPROVED",
        entity_type="staff_attendance_correction",
        entity_id=correction.id,
        summary="Staff attendance correction approved",
        before={"record": before},
        after={
            "record": _snapshot(record, _RECORD_AUDIT_FIELDS),
            "correction_status": correction.status,
        },
    )
    return (await _correction_reads(session, [correction]))[0]


async def reject_correction(
    session: AsyncSession,
    ctx: RequestContext,
    correction: StaffAttendanceCorrection,
    data: CorrectionDecision,
) -> CorrectionRead:
    if correction.version != data.version:
        raise StaleResourceError()
    if correction.status != "PENDING":
        raise ConflictError(
            "Only pending corrections can be rejected.",
            code="STAFF_ATTENDANCE_CORRECTION_NOT_PENDING",
        )
    correction.status = "REJECTED"
    correction.reviewed_by_user_id = ctx.user_id
    correction.reviewed_at = datetime.now(UTC)
    correction.decision_note = data.decision_note
    correction.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="STAFF_ATTENDANCE_CORRECTION_REJECTED",
        entity_type="staff_attendance_correction",
        entity_id=correction.id,
        summary="Staff attendance correction rejected",
        after=_snapshot(correction, _CORRECTION_AUDIT_FIELDS),
    )
    return (await _correction_reads(session, [correction]))[0]


async def read_correction(
    session: AsyncSession, ctx: RequestContext, correction_id: str
) -> CorrectionRead:
    correction = await get_correction_owned(session, ctx, correction_id)
    return (await _correction_reads(session, [correction]))[0]
