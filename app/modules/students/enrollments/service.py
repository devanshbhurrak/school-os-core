"""Enrollment business logic."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.context import RequestContext
from app.core.errors import ConflictError, InvalidRequestError, NotFoundError, StaleResourceError
from app.modules.academic.academic_years.guards import (
    ensure_year_accepts_new_records,
    ensure_year_allows_changes,
)
from app.modules.academic.models import AcademicYear, Cohort
from app.modules.platform_.audit.service import audit, snapshot
from app.modules.platform_.enums import AuditAction
from app.modules.students import repository as student_repo
from app.modules.students.enrollments import repository
from app.modules.students.enrollments.schemas import (
    EnrollmentCreate,
    EnrollmentTransfer,
    EnrollmentUpdate,
    PromotionAssignment,
    PromotionExecuteResponse,
    PromotionPreviewItem,
    PromotionPreviewResponse,
    PromotionResultItem,
)
from app.modules.students.enums import EnrollmentStatus, EnrollmentType, StudentStatus
from app.modules.students.models import Student, StudentEnrollment

_SNAPSHOT_FIELDS = ["student_id", "academic_year_id", "cohort_id", "roll_number", "status", "enrollment_type"]


def _enrollment_snapshot(enrollment: StudentEnrollment) -> dict:
    s = snapshot(enrollment, _SNAPSHOT_FIELDS)
    s["start_date"] = str(enrollment.start_date) if enrollment.start_date else None
    s["end_date"] = str(enrollment.end_date) if enrollment.end_date else None
    return s


async def create(
    session: AsyncSession, ctx: RequestContext, data: EnrollmentCreate
) -> StudentEnrollment:
    if ctx.school_id is None:
        raise InvalidRequestError("No school context is set for this request.")

    # Validate student exists in same school
    student = await student_repo.get_by_id(session, ctx.school_id, data.student_id)
    if student is None:
        raise NotFoundError("The specified student does not exist in this school.", code="STUDENT_NOT_FOUND")

    # Validate cohort exists in same school
    cohort = await session.scalar(
        select(Cohort).where(
            Cohort.id == data.cohort_id,
            Cohort.school_id == ctx.school_id,
            Cohort.deleted_at.is_(None),
        )
    )
    if cohort is None:
        raise NotFoundError("The specified cohort does not exist in this school.", code="COHORT_NOT_FOUND")

    # Validate academic year exists in same school
    academic_year = await session.scalar(
        select(AcademicYear).where(
            AcademicYear.id == data.academic_year_id,
            AcademicYear.school_id == ctx.school_id,
            AcademicYear.deleted_at.is_(None),
        )
    )
    if academic_year is None:
        raise NotFoundError(
            "The specified academic year does not exist in this school.",
            code="ACADEMIC_YEAR_NOT_FOUND",
        )
    await ensure_year_accepts_new_records(session, ctx.school_id, academic_year.id)
    if cohort.academic_year_id != data.academic_year_id:
        raise InvalidRequestError(
            "The cohort does not belong to the specified academic year.",
            code="COHORT_YEAR_MISMATCH",
        )

    # Check no ACTIVE enrollment exists for this student + year
    existing = await repository.get_active_for_student_year(
        session, data.student_id, data.academic_year_id
    )
    if existing is not None:
        raise ConflictError(
            "This student already has an active enrollment for the specified academic year.",
            code="ALREADY_ENROLLED",
            details={"student_id": data.student_id, "academic_year_id": data.academic_year_id},
        )

    # Check roll_number unique in cohort if provided
    if data.roll_number:
        duplicate = await repository.get_active_roll_in_cohort(
            session, data.cohort_id, data.roll_number
        )
        if duplicate is not None:
            raise ConflictError(
                f"Roll number {data.roll_number!r} is already taken in this cohort.",
                code="ROLL_NUMBER_TAKEN",
                details={"roll_number": data.roll_number, "cohort_id": data.cohort_id},
            )

    instance = StudentEnrollment(
        school_id=ctx.school_id,
        organization_id=ctx.organization_id,
        created_by_id=ctx.user_id,
        student_id=data.student_id,
        academic_year_id=data.academic_year_id,
        academic_class_id=data.academic_class_id,
        cohort_id=data.cohort_id,
        roll_number=data.roll_number,
        start_date=data.start_date,
        enrollment_type=data.enrollment_type.value,
        status=EnrollmentStatus.ACTIVE.value,
    )
    session.add(instance)
    try:
        await session.flush()
    except Exception as exc:
        # Race-proofing: a concurrent writer may have committed an ACTIVE
        # enrollment between our check and our flush (uq_enrollment_student_year_active).
        from sqlalchemy.exc import IntegrityError as _IntegrityError

        if isinstance(exc, _IntegrityError) and "uq_enrollment_" in str(exc.orig or exc):
            raise ConflictError(
                "This student already has an active enrollment for the specified academic year.",
                code="ALREADY_ENROLLED",
                details={"student_id": data.student_id, "academic_year_id": data.academic_year_id},
            ) from exc
        raise

    # Attach relations for snapshot/response
    instance.student = student  # type: ignore[assignment]
    instance.cohort = cohort  # type: ignore[assignment]
    instance.academic_year = academic_year  # type: ignore[assignment]

    await audit(
        session, ctx,
        action="ENROLLMENT_CREATED",
        entity_type="student_enrollment",
        entity_id=instance.id,
        summary=f"Enrollment created for student {data.student_id!r}",
        after=_enrollment_snapshot(instance),
    )
    return instance


async def update(
    session: AsyncSession,
    ctx: RequestContext,
    enrollment_id: str,
    data: EnrollmentUpdate,
) -> StudentEnrollment:
    if ctx.school_id is None:
        raise InvalidRequestError("No school context is set for this request.")

    enrollment = await repository.get_by_id(session, enrollment_id, ctx.school_id)
    if enrollment is None:
        raise NotFoundError("The enrollment was not found.", code="ENROLLMENT_NOT_FOUND")

    year = await ensure_year_allows_changes(
        session, ctx.school_id, enrollment.academic_year_id
    )

    if enrollment.version != data.version:
        raise StaleResourceError()

    payload = data.model_dump(exclude={"version"}, exclude_unset=True)
    new_status = payload.get("status", enrollment.status)
    new_status_value = getattr(new_status, "value", new_status)
    new_end_date = payload.get("end_date", enrollment.end_date)
    if new_end_date is not None and new_end_date < enrollment.start_date:
        raise InvalidRequestError(
            "Enrollment end date must be on or after the start date.",
            code="ENROLLMENT_INVALID_DATES",
        )
    if year is not None and year.status == "CLOSING":
        if "roll_number" in payload and payload["roll_number"] != enrollment.roll_number:
            raise ConflictError(
                "Only status and end-date resolution changes are allowed while the academic year is closing.",
                code="ACADEMIC_YEAR_CLOSING",
                details={"academic_year_id": year.id},
            )
        if new_status_value == EnrollmentStatus.ACTIVE.value and enrollment.status != EnrollmentStatus.ACTIVE.value:
            raise ConflictError(
                "Reactivating an enrollment is not allowed while the academic year is closing.",
                code="ACADEMIC_YEAR_CLOSING",
                details={"academic_year_id": year.id},
            )

    before = _enrollment_snapshot(enrollment)
    for field, value in payload.items():
        setattr(enrollment, field, value)
    enrollment.updated_by_id = ctx.user_id
    await session.flush()

    await audit(
        session, ctx,
        action="ENROLLMENT_UPDATED",
        entity_type="student_enrollment",
        entity_id=enrollment.id,
        summary=f"Enrollment {enrollment.id!r} updated",
        before=before,
        after=_enrollment_snapshot(enrollment),
    )
    return enrollment


async def transfer(
    session: AsyncSession,
    ctx: RequestContext,
    enrollment_id: str,
    data: EnrollmentTransfer,
) -> StudentEnrollment:
    if ctx.school_id is None:
        raise InvalidRequestError("No school context is set for this request.")

    old = await repository.get_by_id(session, enrollment_id, ctx.school_id)
    if old is None:
        raise NotFoundError("The enrollment was not found.", code="ENROLLMENT_NOT_FOUND")

    if old.status != EnrollmentStatus.ACTIVE.value:
        raise ConflictError(
            "Only ACTIVE enrollments can be transferred.",
            code="ENROLLMENT_NOT_ACTIVE",
        )

    # Validate new cohort
    new_cohort = await session.scalar(
        select(Cohort).where(
            Cohort.id == data.new_cohort_id,
            Cohort.school_id == ctx.school_id,
            Cohort.deleted_at.is_(None),
        )
    )
    if new_cohort is None:
        raise NotFoundError("The specified cohort does not exist in this school.", code="COHORT_NOT_FOUND")

    year = await ensure_year_allows_changes(session, ctx.school_id, old.academic_year_id)
    if new_cohort.academic_year_id != old.academic_year_id:
        raise InvalidRequestError(
            "The new cohort does not belong to this enrollment's academic year.",
            code="COHORT_YEAR_MISMATCH",
        )
    if new_cohort.academic_class_id != data.new_academic_class_id:
        raise InvalidRequestError(
            "The new academic class does not match the new cohort.",
            code="ENROLLMENT_CLASS_MISMATCH",
        )
    if data.effective_date < old.start_date:
        raise InvalidRequestError(
            "Transfer effective date must be on or after the enrollment start date.",
            code="ENROLLMENT_INVALID_DATES",
        )
    if year is not None and not (year.start_date <= data.effective_date <= year.end_date):
        raise InvalidRequestError(
            "Transfer effective date must fall within the academic year.",
            code="ENROLLMENT_INVALID_DATES",
        )

    before = _enrollment_snapshot(old)

    # End the old enrollment
    old.end_date = data.effective_date
    old.status = EnrollmentStatus.TRANSFERRED.value
    old.updated_by_id = ctx.user_id
    await session.flush()

    await audit(
        session, ctx,
        action="ENROLLMENT_UPDATED",
        entity_type="student_enrollment",
        entity_id=old.id,
        summary=f"Enrollment {old.id!r} ended by transfer",
        before=before,
        after=_enrollment_snapshot(old),
    )

    # Create the new enrollment
    new_enrollment = StudentEnrollment(
        school_id=ctx.school_id,
        organization_id=ctx.organization_id,
        created_by_id=ctx.user_id,
        student_id=old.student_id,
        academic_year_id=old.academic_year_id,
        academic_class_id=data.new_academic_class_id,
        cohort_id=data.new_cohort_id,
        roll_number=None,
        start_date=data.effective_date,
        enrollment_type=EnrollmentType.TRANSFER_IN.value,
        status=EnrollmentStatus.ACTIVE.value,
    )
    session.add(new_enrollment)
    await session.flush()

    new_enrollment.cohort = new_cohort  # type: ignore[assignment]
    new_enrollment.academic_year = old.academic_year  # type: ignore[assignment]
    new_enrollment.student = old.student  # type: ignore[assignment]

    await audit(
        session, ctx,
        action="ENROLLMENT_CREATED",
        entity_type="student_enrollment",
        entity_id=new_enrollment.id,
        summary=f"Enrollment created via transfer for student {old.student_id!r}",
        after=_enrollment_snapshot(new_enrollment),
    )
    return new_enrollment


async def delete(
    session: AsyncSession,
    ctx: RequestContext,
    enrollment_id: str,
    version: int,
) -> None:
    if ctx.school_id is None:
        raise InvalidRequestError("No school context is set for this request.")

    enrollment = await repository.get_by_id(session, enrollment_id, ctx.school_id)
    if enrollment is None:
        raise NotFoundError("The enrollment was not found.", code="ENROLLMENT_NOT_FOUND")

    await ensure_year_allows_changes(session, ctx.school_id, enrollment.academic_year_id)

    if enrollment.version != version:
        raise StaleResourceError()

    if enrollment.status != EnrollmentStatus.ACTIVE.value:
        raise ConflictError(
            "Only ACTIVE enrollments can be deleted.",
            code="ENROLLMENT_NOT_ACTIVE",
        )

    before = _enrollment_snapshot(enrollment)
    await session.delete(enrollment)
    await session.flush()

    await audit(
        session, ctx,
        action="ENROLLMENT_DELETED",
        entity_type="student_enrollment",
        entity_id=enrollment_id,
        summary=f"Enrollment {enrollment_id!r} deleted",
        before=before,
    )


async def get_owned(
    session: AsyncSession, ctx: RequestContext, enrollment_id: str
) -> StudentEnrollment:
    if ctx.school_id is None:
        raise NotFoundError("The enrollment was not found.", code="ENROLLMENT_NOT_FOUND")
    obj = await repository.get_by_id(session, enrollment_id, ctx.school_id)
    if obj is None:
        raise NotFoundError("The enrollment was not found.", code="ENROLLMENT_NOT_FOUND")
    return obj


# --- Promotion service ---

async def preview_promotion(
    session: AsyncSession,
    ctx: RequestContext,
    source_year_id: str,
    destination_year_id: str,
) -> PromotionPreviewResponse:
    """Preview promotion eligibility without modifying any records.

    Returns structured validation for every student with an ACTIVE enrollment
    in the source academic year.
    """
    if ctx.school_id is None:
        raise InvalidRequestError("No school context is set for this request.")

    # Validate source academic year
    source_year = await session.scalar(
        select(AcademicYear).where(
            AcademicYear.id == source_year_id,
            AcademicYear.school_id == ctx.school_id,
            AcademicYear.deleted_at.is_(None),
        )
    )
    if source_year is None:
        raise NotFoundError("Source academic year not found.", code="ACADEMIC_YEAR_NOT_FOUND")

    # Validate destination academic year
    dest_year = await session.scalar(
        select(AcademicYear).where(
            AcademicYear.id == destination_year_id,
            AcademicYear.school_id == ctx.school_id,
            AcademicYear.deleted_at.is_(None),
        )
    )
    if dest_year is None:
        raise NotFoundError("Destination academic year not found.", code="ACADEMIC_YEAR_NOT_FOUND")

    if source_year_id == destination_year_id:
        raise ConflictError(
            "Source and destination academic years must differ.",
            code="SAME_ACADEMIC_YEAR",
        )

    # Get all ACTIVE enrollments in the source year with student + cohort loaded
    source_enrollments = await session.scalars(
        select(StudentEnrollment)
        .options(
            selectinload(StudentEnrollment.student).selectinload(Student.person),
            selectinload(StudentEnrollment.cohort),
        )
        .where(
            StudentEnrollment.academic_year_id == source_year_id,
            StudentEnrollment.school_id == ctx.school_id,
            StudentEnrollment.status == EnrollmentStatus.ACTIVE.value,
        )
    )
    source_enrollments_list = source_enrollments.all()

    # Get existing ACTIVE destination enrollments (student IDs already enrolled)
    dest_enrolled_student_ids = set()
    dest_enrollments = await session.scalars(
        select(StudentEnrollment.student_id).where(
            StudentEnrollment.academic_year_id == destination_year_id,
            StudentEnrollment.school_id == ctx.school_id,
            StudentEnrollment.status == EnrollmentStatus.ACTIVE.value,
        )
    )
    for sid in dest_enrollments.all():
        dest_enrolled_student_ids.add(sid)

    # Get all cohorts in destination year
    dest_cohorts = await session.scalars(
        select(Cohort).where(
            Cohort.academic_year_id == destination_year_id,
            Cohort.school_id == ctx.school_id,
            Cohort.deleted_at.is_(None),
        )
    )
    dest_cohort_list = dest_cohorts.all()

    items: list[PromotionPreviewItem] = []
    eligible_count = 0
    ineligible_count = 0

    for enrollment in source_enrollments_list:
        student = enrollment.student
        item = PromotionPreviewItem(
            student_id=enrollment.student_id,
            student_name=None,
            admission_number=student.admission_number if student else None,
            current_cohort_name=enrollment.cohort.name if enrollment.cohort else None,
            eligible=True,
            block_reason=None,
            suggested_cohort_id=None,
        )

        if student is None:
            item.eligible = False
            item.block_reason = "Student record not found"
            ineligible_count += 1
            items.append(item)
            continue

        person = getattr(student, "person", None)
        if person is not None:
            first = getattr(person, "first_name", "") or ""
            last = getattr(person, "last_name", None)
            item.student_name = " ".join(filter(None, [first, last])) or None

        # Check student status
        if student.status != StudentStatus.ACTIVE.value:
            item.eligible = False
            item.block_reason = f"Student status is {student.status}"
            ineligible_count += 1
            items.append(item)
            continue

        # Check if already enrolled in destination year
        if enrollment.student_id in dest_enrolled_student_ids:
            item.eligible = False
            item.block_reason = "Already enrolled in destination year"
            ineligible_count += 1
            items.append(item)
            continue

        # Suggest a cohort in the same academic class if available
        suggested = None
        for c in dest_cohort_list:
            if c.academic_class_id == enrollment.cohort.academic_class_id:
                suggested = c.id
                break
        if suggested is None and dest_cohort_list:
            suggested = dest_cohort_list[0].id
        item.suggested_cohort_id = suggested

        eligible_count += 1
        items.append(item)

    return PromotionPreviewResponse(
        source_year_name=source_year.name,
        destination_year_name=dest_year.name,
        eligible_count=eligible_count,
        ineligible_count=ineligible_count,
        items=items,
    )


async def execute_promotion(
    session: AsyncSession,
    ctx: RequestContext,
    source_year_id: str,
    destination_year_id: str,
    assignments: list[PromotionAssignment],
) -> PromotionExecuteResponse:
    """Atomically execute promotion for all specified students.

    All-or-nothing: validates everything up front, then executes within a
    single transaction. If any step fails, the entire transaction rolls back
    and no partial results are reported.
    """
    if ctx.school_id is None:
        raise InvalidRequestError("No school context is set for this request.")

    # --- Phase 1: Validate years ---
    source_year = await session.scalar(
        select(AcademicYear).where(
            AcademicYear.id == source_year_id,
            AcademicYear.school_id == ctx.school_id,
            AcademicYear.deleted_at.is_(None),
        )
    )
    if source_year is None:
        raise NotFoundError("Source academic year not found.", code="ACADEMIC_YEAR_NOT_FOUND")

    dest_year = await session.scalar(
        select(AcademicYear).where(
            AcademicYear.id == destination_year_id,
            AcademicYear.school_id == ctx.school_id,
            AcademicYear.deleted_at.is_(None),
        )
    )
    if dest_year is None:
        raise NotFoundError("Destination academic year not found.", code="ACADEMIC_YEAR_NOT_FOUND")

    if source_year_id == destination_year_id:
        raise ConflictError(
            "Source and destination academic years must differ.",
            code="SAME_ACADEMIC_YEAR",
        )

    # Serialize promotion with lifecycle changes on both years.
    await ensure_year_allows_changes(session, ctx.school_id, source_year.id)
    await ensure_year_accepts_new_records(session, ctx.school_id, dest_year.id)

    # --- Phase 2: Validate destination cohorts ---
    dest_cohorts = await session.scalars(
        select(Cohort).where(
            Cohort.academic_year_id == destination_year_id,
            Cohort.deleted_at.is_(None),
        )
    )
    dest_cohort_by_id = {c.id: c for c in dest_cohorts.all()}

    # --- Phase 3: Check for duplicate students in request ---
    seen_student_ids: set[str] = set()
    for assignment in assignments:
        if assignment.student_id in seen_student_ids:
            raise ConflictError(
                f"Student {assignment.student_id} appears multiple times in the request.",
                code="DUPLICATE_STUDENT",
            )
        seen_student_ids.add(assignment.student_id)

    # --- Phase 4: Load source enrollments for all students (single query) ---
    student_ids = [a.student_id for a in assignments]
    source_enrollments_map: dict[str, StudentEnrollment] = {}
    if student_ids:
        source_enrollments = await session.scalars(
            select(StudentEnrollment)
            .options(
                selectinload(StudentEnrollment.student).selectinload(Student.person),
                selectinload(StudentEnrollment.cohort),
            )
            .where(
                StudentEnrollment.student_id.in_(student_ids),
                StudentEnrollment.academic_year_id == source_year_id,
                StudentEnrollment.school_id == ctx.school_id,
                StudentEnrollment.status == EnrollmentStatus.ACTIVE.value,
            )
        )
        for enrollment in source_enrollments.all():
            source_enrollments_map[enrollment.student_id] = enrollment

    # --- Phase 5: Check existing ACTIVE destination enrollments ---
    dest_enrolled_student_ids: set[str] = set()
    dest_enrollments = await session.scalars(
        select(StudentEnrollment.student_id).where(
            StudentEnrollment.academic_year_id == destination_year_id,
            StudentEnrollment.school_id == ctx.school_id,
            StudentEnrollment.status == EnrollmentStatus.ACTIVE.value,
        )
    )
    for sid in dest_enrollments.all():
        dest_enrolled_student_ids.add(sid)

    # --- Phase 6: Validate every assignment ---
    validation_errors: list[PromotionResultItem] = []
    for assignment in assignments:
        source_enrollment = source_enrollments_map.get(assignment.student_id)

        if source_enrollment is None:
            validation_errors.append(PromotionResultItem(
                student_id=assignment.student_id,
                student_name=None,
                status="error",
                destination_cohort_id=assignment.destination_cohort_id,
                destination_enrollment_id=None,
                error_code="NO_SOURCE_ENROLLMENT",
                error_message="No active enrollment in source year",
            ))
            continue

        # Student belongs to this school
        if source_enrollment.student.school_id != ctx.school_id:
            validation_errors.append(PromotionResultItem(
                student_id=assignment.student_id,
                student_name=None,
                status="error",
                destination_cohort_id=assignment.destination_cohort_id,
                destination_enrollment_id=None,
                error_code="CROSS_SCHOOL_STUDENT",
                error_message="Student does not belong to this school",
            ))
            continue

        # Check student status
        if source_enrollment.student.status != StudentStatus.ACTIVE.value:
            validation_errors.append(PromotionResultItem(
                student_id=assignment.student_id,
                student_name=None,
                status="error",
                destination_cohort_id=assignment.destination_cohort_id,
                destination_enrollment_id=None,
                error_code="STUDENT_INELIGIBLE",
                error_message=f"Student status is {source_enrollment.student.status}",
            ))
            continue

        # Destination cohort exists
        dest_cohort = dest_cohort_by_id.get(assignment.destination_cohort_id)
        if dest_cohort is None:
            validation_errors.append(PromotionResultItem(
                student_id=assignment.student_id,
                student_name=None,
                status="error",
                destination_cohort_id=assignment.destination_cohort_id,
                destination_enrollment_id=None,
                error_code="INVALID_COHORT",
                error_message="Destination cohort not found",
            ))
            continue

        # Cohort belongs to the same school
        if dest_cohort.school_id != ctx.school_id:
            validation_errors.append(PromotionResultItem(
                student_id=assignment.student_id,
                student_name=None,
                status="error",
                destination_cohort_id=assignment.destination_cohort_id,
                destination_enrollment_id=None,
                error_code="CROSS_SCHOOL_COHORT",
                error_message="Destination cohort does not belong to this school",
            ))
            continue

        # Cohort belongs to destination year
        if dest_cohort.academic_year_id != destination_year_id:
            validation_errors.append(PromotionResultItem(
                student_id=assignment.student_id,
                student_name=None,
                status="error",
                destination_cohort_id=assignment.destination_cohort_id,
                destination_enrollment_id=None,
                error_code="COHORT_WRONG_YEAR",
                error_message="Cohort does not belong to destination year",
            ))
            continue

        # Academic class matches cohort's class
        if dest_cohort.academic_class_id != assignment.destination_academic_class_id:
            validation_errors.append(PromotionResultItem(
                student_id=assignment.student_id,
                student_name=None,
                status="error",
                destination_cohort_id=assignment.destination_cohort_id,
                destination_enrollment_id=None,
                error_code="CLASS_COHORT_MISMATCH",
                error_message="Academic class does not match cohort's class",
            ))
            continue

        # Not already enrolled in destination year
        if assignment.student_id in dest_enrolled_student_ids:
            validation_errors.append(PromotionResultItem(
                student_id=assignment.student_id,
                student_name=None,
                status="skipped",
                destination_cohort_id=assignment.destination_cohort_id,
                destination_enrollment_id=None,
                error_code="ALREADY_ENROLLED_DESTINATION",
                error_message="Already has active enrollment in destination year",
            ))
            continue

    # If any validation error, reject entire request (all-or-nothing)
    if validation_errors:
        raise ConflictError(
            "Promotion validation failed. No records were modified.",
            code="PROMOTION_VALIDATION_FAILED",
            details={"errors": [e.model_dump() for e in validation_errors]},
        )

    # --- Phase 7: Execute all promotions in a single transaction ---
    results: list[PromotionResultItem] = []
    promoted_count = 0
    skipped_count = 0
    error_count = 0

    try:
        for assignment in assignments:
            source_enrollment = source_enrollments_map[assignment.student_id]

            # End source enrollment
            before_source = _enrollment_snapshot(source_enrollment)
            source_enrollment.end_date = assignment.start_date
            source_enrollment.status = EnrollmentStatus.COMPLETED.value
            source_enrollment.updated_by_id = ctx.user_id
            await session.flush()

            await audit(
                session, ctx,
                action="ENROLLMENT_UPDATED",
                entity_type="student_enrollment",
                entity_id=source_enrollment.id,
                summary=f"Enrollment ended by promotion to {dest_year.name}",
                before=before_source,
                after=_enrollment_snapshot(source_enrollment),
            )

            # Create destination enrollment
            new_enrollment = StudentEnrollment(
                school_id=ctx.school_id,
                organization_id=ctx.organization_id,
                created_by_id=ctx.user_id,
                student_id=assignment.student_id,
                academic_year_id=destination_year_id,
                academic_class_id=assignment.destination_academic_class_id,
                cohort_id=assignment.destination_cohort_id,
                roll_number=None,
                start_date=assignment.start_date,
                enrollment_type=EnrollmentType.PROMOTION.value,
                status=EnrollmentStatus.ACTIVE.value,
                promoted_from_enrollment_id=source_enrollment.id,
            )
            session.add(new_enrollment)
            await session.flush()

            # Load relationships for snapshot
            new_enrollment.cohort = dest_cohort_by_id[assignment.destination_cohort_id]
            new_enrollment.academic_year = dest_year
            new_enrollment.student = source_enrollment.student

            student_name = None
            person = getattr(source_enrollment.student, "person", None)
            if person is not None:
                first = getattr(person, "first_name", "") or ""
                last = getattr(person, "last_name", None)
                student_name = " ".join(filter(None, [first, last])) or None

            await audit(
                session, ctx,
                action=AuditAction.ENROLLMENT_PROMOTED,
                entity_type="student_enrollment",
                entity_id=new_enrollment.id,
                summary=f"Promoted from {source_year.name} to {dest_year.name}",
                before=None,
                after=_enrollment_snapshot(new_enrollment),
            )

            results.append(PromotionResultItem(
                student_id=assignment.student_id,
                student_name=student_name,
                status="promoted",
                destination_cohort_id=assignment.destination_cohort_id,
                destination_enrollment_id=new_enrollment.id,
                error_code=None,
                error_message=None,
            ))
            promoted_count += 1

    except Exception:
        await session.rollback()
        raise

    return PromotionExecuteResponse(
        promoted_count=promoted_count,
        skipped_count=skipped_count,
        error_count=error_count,
        results=results,
    )
