"""AcademicYear business logic including the explicit lifecycle."""
from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext
from app.core.errors import (
    ConflictError,
    InvalidRequestError,
    NotFoundError,
    StaleResourceError,
)
from app.modules.academic.academic_years import repository
from app.modules.academic.academic_years.schemas import (
    AcademicYearCreate,
    AcademicYearUpdate,
    ClosureBlocker,
    ClosureValidationRead,
    ClosureWarning,
)
from app.modules.academic.enums import AcademicYearStatus
from app.modules.academic.models import AcademicYear
from app.modules.platform_.audit.service import audit, snapshot

_SNAPSHOT_FIELDS = ["code", "name", "is_current", "status"]

_ALLOWED_TRANSITIONS: dict[AcademicYearStatus, frozenset[AcademicYearStatus]] = {
    AcademicYearStatus.PLANNED: frozenset({AcademicYearStatus.ACTIVE}),
    AcademicYearStatus.ACTIVE: frozenset({AcademicYearStatus.CLOSING}),
    AcademicYearStatus.CLOSING: frozenset({AcademicYearStatus.ARCHIVED}),
    AcademicYearStatus.ARCHIVED: frozenset(),
}


def _year_snapshot(year: AcademicYear) -> dict:
    s = snapshot(year, _SNAPSHOT_FIELDS)
    s["start_date"] = str(year.start_date) if year.start_date else None
    s["end_date"] = str(year.end_date) if year.end_date else None
    return s


def _raise_for_year_integrity(exc: DBAPIError) -> None:
    message = str(exc)
    if (
        "ex_academic_years_no_overlap" in message
        or "deadlock detected" in message
    ):
        raise ConflictError(
            "These dates overlap an existing academic year for this school.",
            code="ACADEMIC_YEAR_DATE_OVERLAP",
        ) from exc
    if (
        "uq_academic_years_one_active_per_school" in message
        or "uq_academic_years_one_current_per_school" in message
    ):
        raise ConflictError(
            "Another academic year is already active for this school.",
            code="ACADEMIC_YEAR_ALREADY_ACTIVE",
        ) from exc
    raise exc


def _validate_dates(start_date: date, end_date: date) -> None:
    if start_date >= end_date:
        raise InvalidRequestError(
            "The academic year start date must be before the end date.",
            code="ACADEMIC_YEAR_INVALID_DATES",
            details={"start_date": str(start_date), "end_date": str(end_date)},
        )


async def _ensure_no_overlap(
    session: AsyncSession,
    school_id: str,
    start_date: date,
    end_date: date,
    *,
    exclude_id: str | None = None,
) -> None:
    overlap = await repository.get_overlapping(
        session, school_id, start_date, end_date, exclude_id=exclude_id
    )
    if overlap is not None:
        raise ConflictError(
            "These dates overlap an existing academic year for this school.",
            code="ACADEMIC_YEAR_DATE_OVERLAP",
            details={
                "overlapping_academic_year_id": overlap.id,
                "overlapping_code": overlap.code,
            },
        )


def _ensure_transition(year: AcademicYear, target: AcademicYearStatus) -> None:
    current = AcademicYearStatus(year.status)
    if target not in _ALLOWED_TRANSITIONS[current]:
        raise ConflictError(
            f"Academic year cannot move from {current.value} to {target.value}.",
            code="INVALID_ACADEMIC_YEAR_TRANSITION",
            details={
                "current_status": current.value,
                "target_status": target.value,
                "allowed_targets": sorted(
                    s.value for s in _ALLOWED_TRANSITIONS[current]
                ),
            },
        )


async def create(session: AsyncSession, ctx: RequestContext, data: AcademicYearCreate) -> AcademicYear:
    if ctx.school_id is None:
        raise InvalidRequestError("No school context is set for this request.")

    _validate_dates(data.start_date, data.end_date)

    if await repository.get_by_code(session, ctx.school_id, data.code):
        raise ConflictError(
            f"An academic year with code {data.code!r} already exists.",
            code="ACADEMIC_YEAR_CODE_TAKEN",
            details={"code": data.code},
        )

    await repository.lock_year_writes(session, ctx.school_id)
    await _ensure_no_overlap(session, ctx.school_id, data.start_date, data.end_date)

    instance = AcademicYear(
        school_id=ctx.school_id,
        organization_id=ctx.organization_id,
        created_by_id=ctx.user_id,
        code=data.code,
        name=data.name,
        start_date=data.start_date,
        end_date=data.end_date,
        # PLANNED is never current; is_current is derived from status.
        is_current=False,
        # Initial lifecycle state is controlled by the backend.
        status=AcademicYearStatus.PLANNED.value,
    )
    session.add(instance)
    try:
        await session.flush()
    except DBAPIError as exc:
        _raise_for_year_integrity(exc)

    await audit(
        session, ctx,
        action="ACADEMIC_YEAR_CREATED",
        entity_type="academic_year",
        entity_id=instance.id,
        summary=f"Academic year {instance.code!r} created",
        after=_year_snapshot(instance),
    )
    return instance


async def update(
    session: AsyncSession,
    ctx: RequestContext,
    year: AcademicYear,
    data: AcademicYearUpdate,
) -> AcademicYear:
    if ctx.school_id is None:
        raise NotFoundError("The academic year was not found.", code="ACADEMIC_YEAR_NOT_FOUND")
    await repository.lock_year_writes(session, ctx.school_id)
    locked = await repository.get_by_id_for_update(session, ctx.school_id, year.id)
    if locked is None:
        raise NotFoundError("The academic year was not found.", code="ACADEMIC_YEAR_NOT_FOUND")
    year = locked
    if year.status == AcademicYearStatus.ARCHIVED.value:
        raise ConflictError(
            "Archived academic years cannot be modified.",
            code="ACADEMIC_YEAR_ARCHIVED",
            details={"academic_year_id": year.id},
        )
    if year.status == AcademicYearStatus.CLOSING.value:
        raise ConflictError(
            "Academic years that are closing cannot be edited except through lifecycle actions.",
            code="ACADEMIC_YEAR_CLOSING",
            details={"academic_year_id": year.id},
        )
    if year.version != data.version:
        raise StaleResourceError()

    payload = data.model_dump(exclude={"version"}, exclude_none=True)
    new_start = payload.get("start_date", year.start_date)
    new_end = payload.get("end_date", year.end_date)
    _validate_dates(new_start, new_end)
    if "start_date" in payload or "end_date" in payload:
        await _ensure_no_overlap(
            session, year.school_id, new_start, new_end, exclude_id=year.id
        )

    before = _year_snapshot(year)
    for field, value in payload.items():
        setattr(year, field, value)
    year.updated_by_id = ctx.user_id
    try:
        await session.flush()
    except DBAPIError as exc:
        _raise_for_year_integrity(exc)

    await audit(
        session, ctx,
        action="ACADEMIC_YEAR_UPDATED",
        entity_type="academic_year",
        entity_id=year.id,
        summary=f"Academic year {year.code!r} updated",
        before=before,
        after=_year_snapshot(year),
    )
    return year


async def delete(session: AsyncSession, ctx: RequestContext, year: AcademicYear, version: int) -> None:
    if ctx.school_id is None:
        raise NotFoundError("The academic year was not found.", code="ACADEMIC_YEAR_NOT_FOUND")
    await repository.lock_year_writes(session, ctx.school_id)
    locked = await repository.get_by_id_for_update(session, ctx.school_id, year.id)
    if locked is None:
        raise NotFoundError("The academic year was not found.", code="ACADEMIC_YEAR_NOT_FOUND")
    year = locked
    if year.status == AcademicYearStatus.ARCHIVED.value:
        raise ConflictError(
            "Archived academic years cannot be deleted.",
            code="ACADEMIC_YEAR_ARCHIVED",
            details={"academic_year_id": year.id},
        )
    if year.status != AcademicYearStatus.PLANNED.value:
        raise ConflictError(
            "Only planned academic years can be deleted.",
            code="ACADEMIC_YEAR_NOT_DELETABLE",
            details={"academic_year_id": year.id, "status": year.status},
        )
    if year.version != version:
        raise StaleResourceError()

    before = _year_snapshot(year)
    year.deleted_at = datetime.now(UTC)
    year.updated_by_id = ctx.user_id
    await session.flush()

    await audit(
        session, ctx,
        action="ACADEMIC_YEAR_DELETED",
        entity_type="academic_year",
        entity_id=year.id,
        summary=f"Academic year {year.code!r} deleted",
        before=before,
    )


async def get_owned(session: AsyncSession, ctx: RequestContext, year_id: str) -> AcademicYear:
    if ctx.school_id is None:
        raise NotFoundError("The academic year was not found.", code="ACADEMIC_YEAR_NOT_FOUND")
    obj = await repository.get_by_id(session, ctx.school_id, year_id)
    if obj is None:
        raise NotFoundError("The academic year was not found.", code="ACADEMIC_YEAR_NOT_FOUND")
    return obj


async def _get_owned_for_update(
    session: AsyncSession, ctx: RequestContext, year_id: str
) -> AcademicYear:
    if ctx.school_id is None:
        raise NotFoundError("The academic year was not found.", code="ACADEMIC_YEAR_NOT_FOUND")
    obj = await repository.get_by_id_for_update(session, ctx.school_id, year_id)
    if obj is None:
        raise NotFoundError("The academic year was not found.", code="ACADEMIC_YEAR_NOT_FOUND")
    return obj


# ---------------------------------------------------------------------------
# Closure validation
# ---------------------------------------------------------------------------


async def _evaluate_closure(
    session: AsyncSession, school_id: str, year: AcademicYear
) -> ClosureValidationRead:
    blockers: list[ClosureBlocker] = []
    warnings: list[ClosureWarning] = []

    count, sample = await repository.draft_attendance_sessions(session, school_id, year.id)
    if count:
        blockers.append(
            ClosureBlocker(
                code="DRAFT_ATTENDANCE_SESSIONS",
                description=f"{count} attendance session(s) are still in DRAFT and not submitted.",
                entity_type="attendance_session",
                sample_entity_ids=sample,
                affected_count=count,
                recommended_resolution=(
                    "Submit or resolve the draft attendance sessions before closing the year."
                ),
            )
        )

    count, sample = await repository.enrollment_year_mismatches(session, school_id, year.id)
    if count:
        blockers.append(
            ClosureBlocker(
                code="ENROLLMENT_YEAR_MISMATCH",
                description=(
                    f"{count} enrollment(s) reference a cohort that belongs to another academic year."
                ),
                entity_type="student_enrollment",
                sample_entity_ids=sample,
                affected_count=count,
                recommended_resolution=(
                    "Correct the enrollment or cohort academic-year relationship before closing."
                ),
            )
        )

    count, sample = await repository.enrollment_class_mismatches(session, school_id, year.id)
    if count:
        blockers.append(
            ClosureBlocker(
                code="ENROLLMENT_CLASS_MISMATCH",
                description=(
                    f"{count} enrollment(s) reference a class that does not match their cohort."
                ),
                entity_type="student_enrollment",
                sample_entity_ids=sample,
                affected_count=count,
                recommended_resolution=(
                    "Align the enrollment's class and cohort before closing the year."
                ),
            )
        )

    count, sample = await repository.enrollment_deleted_cohorts(session, school_id, year.id)
    if count:
        blockers.append(
            ClosureBlocker(
                code="ENROLLMENT_COHORT_DELETED",
                description=(
                    f"{count} enrollment(s) reference a deleted cohort."
                ),
                entity_type="student_enrollment",
                sample_entity_ids=sample,
                affected_count=count,
                recommended_resolution=(
                    "Move the student to a valid cohort or correct the enrollment before closing."
                ),
            )
        )

    count, sample = await repository.enrollment_invalid_dates(
        session, school_id, year.id, year.start_date, year.end_date
    )
    if count:
        blockers.append(
            ClosureBlocker(
                code="ENROLLMENT_INVALID_DATES",
                description=(
                    f"{count} enrollment(s) have invalid or out-of-range effective dates."
                ),
                entity_type="student_enrollment",
                sample_entity_ids=sample,
                affected_count=count,
                recommended_resolution=(
                    "Correct enrollment start/end dates so they are ordered and within the academic year."
                ),
            )
        )

    count, sample = await repository.enrollment_student_status_mismatches(
        session, school_id, year.id
    )
    if count:
        blockers.append(
            ClosureBlocker(
                code="ENROLLMENT_STUDENT_STATUS_MISMATCH",
                description=(
                    f"{count} ACTIVE enrollment(s) belong to students who are not ACTIVE."
                ),
                entity_type="student_enrollment",
                sample_entity_ids=sample,
                affected_count=count,
                recommended_resolution=(
                    "Complete the withdrawal/transfer/graduation or correct the enrollment status."
                ),
            )
        )

    count, sample = await repository.draft_timetables(session, school_id, year.id)
    if count:
        blockers.append(
            ClosureBlocker(
                code="DRAFT_TIMETABLES",
                description=f"{count} timetable(s) are still in DRAFT for this academic year.",
                entity_type="timetable",
                sample_entity_ids=sample,
                affected_count=count,
                recommended_resolution=(
                    "Publish or archive draft timetables before closing the year."
                ),
            )
        )

    count, sample = await repository.teacher_assignment_year_mismatches(
        session, school_id, year.id
    )
    if count:
        blockers.append(
            ClosureBlocker(
                code="TEACHER_ASSIGNMENT_YEAR_MISMATCH",
                description=(
                    f"{count} teacher assignment(s) reference a cohort from another academic year."
                ),
                entity_type="teacher_assignment",
                sample_entity_ids=sample,
                affected_count=count,
                recommended_resolution=(
                    "Correct the teacher assignment or cohort academic-year relationship."
                ),
            )
        )

    count, sample = await repository.active_enrollments(session, school_id, year.id)
    if count:
        warnings.append(
            ClosureWarning(
                code="ACTIVE_ENROLLMENTS",
                description=(
                    f"{count} student enrollment(s) are ACTIVE for this year. "
                    "These are valid placements; archival preserves them. "
                    "Run promotion/withdrawal first if your school process requires it."
                ),
                entity_type="student_enrollment",
                sample_entity_ids=sample,
                affected_count=count,
                recommended_resolution=(
                    "If required, process promotion, transfer, withdrawal or completion first. "
                    "Otherwise closure may proceed; historical enrollments remain preserved."
                ),
            )
        )

    count, sample = await repository.active_terms(session, school_id, year.id)
    if count:
        warnings.append(
            ClosureWarning(
                code="ACTIVE_TERMS",
                description=f"{count} academic term(s) are still marked ACTIVE.",
                entity_type="academic_term",
                sample_entity_ids=sample,
                affected_count=count,
                recommended_resolution=(
                    "Close the academic terms if your school process requires term closure first."
                ),
            )
        )

    # ImportJob has no academic_year_id column, so pending imports cannot be
    # reliably attributed to a specific academic year. Report them as a
    # non-blocking warning rather than inventing an association.
    count, sample = await repository.pending_import_jobs(session, school_id)
    if count:
        warnings.append(
            ClosureWarning(
                code="PENDING_IMPORTS_UNSCOPED",
                description=(
                    f"{count} import job(s) for this school are pending or processing. "
                    "Import jobs are not linked to an academic year, so association cannot be verified."
                ),
                entity_type="import_job",
                sample_entity_ids=sample,
                affected_count=count,
                recommended_resolution=(
                    "Review the school's import jobs manually and confirm none affect this year."
                ),
            )
        )

    return ClosureValidationRead(
        academic_year_id=year.id,
        status=AcademicYearStatus(year.status),
        can_close=year.status in {
            AcademicYearStatus.ACTIVE.value,
            AcademicYearStatus.CLOSING.value,
        } and not blockers,
        blockers=blockers,
        warnings=warnings,
        validated_at=datetime.now(UTC),
    )


async def validate_closure(
    session: AsyncSession, ctx: RequestContext, year_id: str
) -> ClosureValidationRead:
    year = await get_owned(session, ctx, year_id)
    return await _evaluate_closure(session, year.school_id, year)


# ---------------------------------------------------------------------------
# Lifecycle transitions
# ---------------------------------------------------------------------------


async def activate(
    session: AsyncSession, ctx: RequestContext, year_id: str, version: int
) -> AcademicYear:
    year = await _get_owned_for_update(session, ctx, year_id)
    if year.version != version:
        raise StaleResourceError()
    _ensure_transition(year, AcademicYearStatus.ACTIVE)

    active = await repository.get_active(session, year.school_id, exclude_id=year.id)
    if active is not None:
        raise ConflictError(
            "Another academic year is already active for this school.",
            code="ACADEMIC_YEAR_ALREADY_ACTIVE",
            details={"active_academic_year_id": active.id, "active_code": active.code},
        )

    before = _year_snapshot(year)
    year.status = AcademicYearStatus.ACTIVE.value
    year.is_current = True
    year.updated_by_id = ctx.user_id
    try:
        await session.flush()
    except DBAPIError as exc:
        _raise_for_year_integrity(exc)

    await audit(
        session, ctx,
        action="ACADEMIC_YEAR_ACTIVATED",
        entity_type="academic_year",
        entity_id=year.id,
        summary=f"Academic year {year.code!r} activated",
        before=before,
        after=_year_snapshot(year),
    )
    return year


async def close(
    session: AsyncSession, ctx: RequestContext, year_id: str, version: int
) -> AcademicYear:
    year = await _get_owned_for_update(session, ctx, year_id)
    if year.version != version:
        raise StaleResourceError()
    _ensure_transition(year, AcademicYearStatus.CLOSING)

    validation = await _evaluate_closure(session, year.school_id, year)
    if not validation.can_close:
        raise ConflictError(
            "Academic year closure is blocked by outstanding issues.",
            code="ACADEMIC_YEAR_CLOSURE_BLOCKED",
            details={
                "blockers": [b.model_dump(mode="json") for b in validation.blockers],
                "warnings": [w.model_dump(mode="json") for w in validation.warnings],
            },
        )

    before = _year_snapshot(year)
    year.status = AcademicYearStatus.CLOSING.value
    year.is_current = False
    year.updated_by_id = ctx.user_id
    await session.flush()

    await audit(
        session, ctx,
        action="ACADEMIC_YEAR_CLOSING_STARTED",
        entity_type="academic_year",
        entity_id=year.id,
        summary=f"Academic year {year.code!r} entered closing",
        before=before,
        after=_year_snapshot(year),
    )
    return year


async def archive(
    session: AsyncSession, ctx: RequestContext, year_id: str, version: int
) -> AcademicYear:
    year = await _get_owned_for_update(session, ctx, year_id)
    if year.version != version:
        raise StaleResourceError()
    _ensure_transition(year, AcademicYearStatus.ARCHIVED)

    validation = await _evaluate_closure(session, year.school_id, year)
    if not validation.can_close:
        raise ConflictError(
            "Academic year closure is blocked by outstanding issues.",
            code="ACADEMIC_YEAR_CLOSURE_BLOCKED",
            details={
                "blockers": [b.model_dump(mode="json") for b in validation.blockers],
                "warnings": [w.model_dump(mode="json") for w in validation.warnings],
            },
        )

    before = _year_snapshot(year)
    year.status = AcademicYearStatus.ARCHIVED.value
    year.is_current = False
    year.archived_at = datetime.now(UTC)
    year.updated_by_id = ctx.user_id
    await session.flush()

    await audit(
        session, ctx,
        action="ACADEMIC_YEAR_ARCHIVED",
        entity_type="academic_year",
        entity_id=year.id,
        summary=f"Academic year {year.code!r} archived",
        before=before,
        after=_year_snapshot(year),
    )
    return year
