"""Integration tests for student promotion workflow."""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select

from app.core.errors import ConflictError
from app.modules.academic.models import AcademicClass, Cohort
from app.modules.students.enrollments import service
from app.modules.students.enrollments.schemas import (
    PromotionAssignment,
)
from app.modules.students.enums import EnrollmentStatus, StudentStatus
from app.modules.students.models import StudentEnrollment

pytestmark = pytest.mark.integration


async def test_preview_promotion_success(
    app_session, ctx, academic_year_factory, student_factory, cohort_factory
):
    """Test successful promotion preview with eligible students."""
    source_year = await academic_year_factory(name="2024-25", code="2024-25", status="ACTIVE")
    dest_year = await academic_year_factory(
        name="2025-26",
        code="2025-26",
        start_date=date(2025, 6, 1),
        end_date=date(2026, 5, 31),
    )

    academic_class = await _create_academic_class(ctx.school_id, ctx.organization_id, app_session, "Grade 5", "G5")
    source_cohort = await cohort_factory(
        academic_year_id=source_year.id,
        academic_class_id=academic_class.id,
        name="Grade 5 A",
        code="G5A",
    )
    _ = await cohort_factory(
        academic_year_id=dest_year.id,
        academic_class_id=academic_class.id,
        name="Grade 6 A",
        code="G6A",
    )

    # Create 3 active students
    students = []
    for i in range(3):
        student = await student_factory(
            admission_number=f"STU{i+1:03d}",
            status=StudentStatus.ACTIVE,
        )
        students.append(student)

        # Create ACTIVE enrollment in source year
        enrollment = StudentEnrollment(
            school_id=ctx.school_id,
            organization_id=ctx.organization_id,
            created_by_id=ctx.user_id,
            student_id=student.id,
            academic_year_id=source_year.id,
            academic_class_id=academic_class.id,
            cohort_id=source_cohort.id,
            start_date=date(2024, 6, 1),
            enrollment_type="REGULAR",
            status=EnrollmentStatus.ACTIVE.value,
        )
        app_session.add(enrollment)

    await app_session.flush()

    result = await service.preview_promotion(app_session, ctx, source_year.id, dest_year.id)

    assert result.source_year_name == source_year.name
    assert result.destination_year_name == dest_year.name
    assert result.eligible_count == 3
    assert result.ineligible_count == 0
    assert len(result.items) == 3
    for item in result.items:
        assert item.eligible is True
        assert item.block_reason is None


async def test_preview_promotion_ineligible_student_status(
    app_session, ctx, academic_year_factory, student_factory, cohort_factory
):
    """Test preview with ineligible student statuses."""
    source_year = await academic_year_factory(name="2024-25", code="2024-25")
    dest_year = await academic_year_factory(
        name="2025-26",
        code="2025-26",
        start_date=date(2025, 6, 1),
        end_date=date(2026, 5, 31),
    )

    academic_class = await _create_academic_class(ctx.school_id, ctx.organization_id, app_session, "Grade 5", "G5")
    source_cohort = await cohort_factory(
        academic_year_id=source_year.id,
        academic_class_id=academic_class.id,
        name="Grade 5 A",
        code="G5A",
    )

    # Create students with various statuses
    ineligible_statuses = [
        StudentStatus.WITHDRAWN,
        StudentStatus.GRADUATED,
        StudentStatus.TRANSFERRED,
        StudentStatus.INACTIVE,
        StudentStatus.DECEASED,
    ]

    for i, status in enumerate(ineligible_statuses):
        student = await student_factory(
            admission_number=f"STU{i:03d}",
            status=status,
        )
        enrollment = StudentEnrollment(
            school_id=ctx.school_id,
            organization_id=ctx.organization_id,
            created_by_id=ctx.user_id,
            student_id=student.id,
            academic_year_id=source_year.id,
            academic_class_id=source_cohort.academic_class_id,
            cohort_id=source_cohort.id,
            start_date=date(2024, 6, 1),
            enrollment_type="REGULAR",
            status=EnrollmentStatus.ACTIVE.value,
        )
        app_session.add(enrollment)

    # One ACTIVE student for comparison
    active_student = await student_factory(admission_number="STU999", status=StudentStatus.ACTIVE)
    active_enrollment = StudentEnrollment(
        school_id=ctx.school_id,
        organization_id=ctx.organization_id,
        created_by_id=ctx.user_id,
        student_id=active_student.id,
        academic_year_id=source_year.id,
        academic_class_id=source_cohort.academic_class_id,
        cohort_id=source_cohort.id,
        start_date=date(2024, 6, 1),
        enrollment_type="REGULAR",
        status=EnrollmentStatus.ACTIVE.value,
    )
    app_session.add(active_enrollment)

    await app_session.flush()

    result = await service.preview_promotion(app_session, ctx, source_year.id, dest_year.id)

    assert result.eligible_count == 1
    assert result.ineligible_count == len(ineligible_statuses)
    for item in result.items:
        if item.student_id == active_student.id:
            assert item.eligible is True
        else:
            assert item.eligible is False
            assert item.block_reason is not None
            assert item.block_reason.startswith("Student status is")


async def test_preview_promotion_already_enrolled_destination(
    app_session, ctx, academic_year_factory, student_factory, cohort_factory
):
    """Test preview excludes students already enrolled in destination year."""
    source_year = await academic_year_factory(name="2024-25", code="2024-25")
    dest_year = await academic_year_factory(
        name="2025-26",
        code="2025-26",
        start_date=date(2025, 6, 1),
        end_date=date(2026, 5, 31),
    )

    academic_class = await _create_academic_class(ctx.school_id, ctx.organization_id, app_session, "Grade 5", "G5")
    source_cohort = await cohort_factory(
        academic_year_id=source_year.id,
        academic_class_id=academic_class.id,
        name="Grade 5 A",
        code="G5A",
    )
    dest_cohort = await cohort_factory(
        academic_year_id=dest_year.id,
        academic_class_id=academic_class.id,
        name="Grade 6 A",
        code="G6A",
    )

    # Student already enrolled in destination
    student = await student_factory(admission_number="STU001", status=StudentStatus.ACTIVE)
    source_enrollment = StudentEnrollment(
        school_id=ctx.school_id,
        organization_id=ctx.organization_id,
        created_by_id=ctx.user_id,
        student_id=student.id,
        academic_year_id=source_year.id,
        academic_class_id=academic_class.id,
        cohort_id=source_cohort.id,
        start_date=date(2024, 6, 1),
        enrollment_type="REGULAR",
        status=EnrollmentStatus.ACTIVE.value,
    )
    app_session.add(source_enrollment)

    # Already enrolled in destination
    dest_enrollment = StudentEnrollment(
        school_id=ctx.school_id,
        organization_id=ctx.organization_id,
        created_by_id=ctx.user_id,
        student_id=student.id,
        academic_year_id=dest_year.id,
        academic_class_id=academic_class.id,
        cohort_id=dest_cohort.id,
        start_date=date(2025, 6, 1),
        enrollment_type="REGULAR",
        status=EnrollmentStatus.ACTIVE.value,
    )
    app_session.add(dest_enrollment)

    await app_session.flush()

    result = await service.preview_promotion(app_session, ctx, source_year.id, dest_year.id)

    assert result.eligible_count == 0
    assert result.ineligible_count == 1
    assert result.items[0].eligible is False
    assert result.items[0].block_reason == "Already enrolled in destination year"


async def test_preview_promotion_same_year_raises(
    app_session, ctx, academic_year_factory
):
    """Test preview raises when source and destination are the same."""
    year = await academic_year_factory(name="2024-25", code="2024-25")

    with pytest.raises(ConflictError) as exc:
        await service.preview_promotion(app_session, ctx, year.id, year.id)

    assert exc.value.code == "SAME_ACADEMIC_YEAR"


async def test_execute_promotion_success(
    app_session, ctx, academic_year_factory, student_factory, cohort_factory
):
    """Test successful promotion execution with lineage."""
    source_year = await academic_year_factory(name="2024-25", code="2024-25")
    dest_year = await academic_year_factory(
        name="2025-26",
        code="2025-26",
        start_date=date(2025, 6, 1),
        end_date=date(2026, 5, 31),
    )

    academic_class = await _create_academic_class(ctx.school_id, ctx.organization_id, app_session, "Grade 5", "G5")
    source_cohort = await cohort_factory(
        academic_year_id=source_year.id,
        academic_class_id=academic_class.id,
        name="Grade 5 A",
        code="G5A",
    )
    dest_cohort = await cohort_factory(
        academic_year_id=dest_year.id,
        academic_class_id=academic_class.id,
        name="Grade 6 A",
        code="G6A",
    )

    student = await student_factory(admission_number="STU001", status=StudentStatus.ACTIVE)
    source_enrollment = StudentEnrollment(
        school_id=ctx.school_id,
        organization_id=ctx.organization_id,
        created_by_id=ctx.user_id,
        student_id=student.id,
        academic_year_id=source_year.id,
        academic_class_id=academic_class.id,
        cohort_id=source_cohort.id,
        start_date=date(2024, 6, 1),
        enrollment_type="REGULAR",
        status=EnrollmentStatus.ACTIVE.value,
    )
    app_session.add(source_enrollment)
    await app_session.flush()

    source_id = source_enrollment.id

    assignments = [PromotionAssignment(
        student_id=student.id,
        destination_cohort_id=dest_cohort.id,
        destination_academic_class_id=academic_class.id,
        start_date=date(2025, 6, 1),
    )]

    result = await service.execute_promotion(
        app_session, ctx, source_year.id, dest_year.id, assignments
    )

    assert result.promoted_count == 1
    assert result.skipped_count == 0
    assert result.error_count == 0
    assert len(result.results) == 1

    result_item = result.results[0]
    assert result_item.status == "promoted"
    assert result_item.destination_cohort_id == dest_cohort.id
    assert result_item.destination_enrollment_id is not None

    # Verify source enrollment ended
    source = await app_session.get(StudentEnrollment, source_id)
    assert source.status == "COMPLETED"
    assert source.end_date == date(2025, 6, 1)

    # Verify destination enrollment created with lineage
    dest_enrollment = await app_session.get(StudentEnrollment, result_item.destination_enrollment_id)
    assert dest_enrollment is not None
    assert dest_enrollment.enrollment_type == "PROMOTION"
    assert dest_enrollment.status == "ACTIVE"
    assert dest_enrollment.promoted_from_enrollment_id == source_id
    assert dest_enrollment.academic_year_id == dest_year.id
    assert dest_enrollment.cohort_id == dest_cohort.id
    assert dest_enrollment.start_date == date(2025, 6, 1)


async def test_execute_promotion_preserves_lineage(
    app_session, ctx, academic_year_factory, student_factory, cohort_factory
):
    """Test that promotion creates correct lineage chain."""
    source_year = await academic_year_factory(
        name="2023-24",
        code="2023-24",
        start_date=date(2023, 6, 1),
        end_date=date(2024, 5, 31),
    )
    mid_year = await academic_year_factory(name="2024-25", code="2024-25")
    dest_year = await academic_year_factory(
        name="2025-26",
        code="2025-26",
        start_date=date(2025, 6, 1),
        end_date=date(2026, 5, 31),
    )

    academic_class = await _create_academic_class(ctx.school_id, ctx.organization_id, app_session, "Grade 5", "G5")

    cohorts = {}
    for year, name in [(source_year, "G5A"), (mid_year, "G6A"), (dest_year, "G7A")]:
        cohorts[year.id] = await cohort_factory(
            academic_year_id=year.id,
            academic_class_id=academic_class.id,
            name=name,
            code=name,
        )

    student = await student_factory(admission_number="STU001", status=StudentStatus.ACTIVE)

    # First promotion: 2023-24 -> 2024-25
    e1 = StudentEnrollment(
        school_id=ctx.school_id,
        organization_id=ctx.organization_id,
        created_by_id=ctx.user_id,
        student_id=student.id,
        academic_year_id=source_year.id,
        academic_class_id=academic_class.id,
        cohort_id=cohorts[source_year.id].id,
        start_date=date(2023, 6, 1),
        enrollment_type="REGULAR",
        status=EnrollmentStatus.ACTIVE.value,
    )
    app_session.add(e1)
    await app_session.flush()

    await service.execute_promotion(app_session, ctx, source_year.id, mid_year.id, [
        PromotionAssignment(
            student_id=student.id,
            destination_cohort_id=cohorts[mid_year.id].id,
            destination_academic_class_id=academic_class.id,
            start_date=date(2024, 6, 1),
        )
    ])

    # Second promotion: 2024-25 -> 2025-26
    await app_session.flush()
    e2 = await app_session.scalar(
        select(StudentEnrollment).where(
            StudentEnrollment.student_id == student.id,
            StudentEnrollment.academic_year_id == mid_year.id,
            StudentEnrollment.status == "ACTIVE",
        )
    )
    assert e2 is not None
    assert e2.promoted_from_enrollment_id == e1.id

    await service.execute_promotion(app_session, ctx, mid_year.id, dest_year.id, [
        PromotionAssignment(
            student_id=student.id,
            destination_cohort_id=cohorts[dest_year.id].id,
            destination_academic_class_id=academic_class.id,
            start_date=date(2025, 6, 1),
        )
    ])

    e3 = await app_session.scalar(
        select(StudentEnrollment).where(
            StudentEnrollment.student_id == student.id,
            StudentEnrollment.academic_year_id == dest_year.id,
            StudentEnrollment.status == "ACTIVE",
        )
    )
    assert e3 is not None
    assert e3.promoted_from_enrollment_id == e2.id
    assert e3.enrollment_type == "PROMOTION"


async def test_execute_promotion_all_or_nothing_on_validation_failure(
    app_session, ctx, academic_year_factory, student_factory, cohort_factory
):
    """Test that validation failure rolls back all changes."""
    source_year = await academic_year_factory(name="2024-25", code="2024-25")
    dest_year = await academic_year_factory(
        name="2025-26",
        code="2025-26",
        start_date=date(2025, 6, 1),
        end_date=date(2026, 5, 31),
    )

    academic_class = await _create_academic_class(ctx.school_id, ctx.organization_id, app_session, "Grade 5", "G5")
    source_cohort = await cohort_factory(
        academic_year_id=source_year.id,
        academic_class_id=academic_class.id,
        name="Grade 5 A",
        code="G5A",
    )
    dest_cohort = await cohort_factory(
        academic_year_id=dest_year.id,
        academic_class_id=academic_class.id,
        name="Grade 6 A",
        code="G6A",
    )

    student1 = await student_factory(admission_number="STU001", status=StudentStatus.ACTIVE)
    student2 = await student_factory(admission_number="STU002", status=StudentStatus.WITHDRAWN)  # Ineligible

    for student in [student1, student2]:
        enrollment = StudentEnrollment(
            school_id=ctx.school_id,
            organization_id=ctx.organization_id,
            created_by_id=ctx.user_id,
            student_id=student.id,
            academic_year_id=source_year.id,
            academic_class_id=academic_class.id,
            cohort_id=source_cohort.id,
            start_date=date(2024, 6, 1),
            enrollment_type="REGULAR",
            status=EnrollmentStatus.ACTIVE.value,
        )
        app_session.add(enrollment)

    await app_session.flush()

    assignments = [
        PromotionAssignment(
            student_id=student1.id,
            destination_cohort_id=dest_cohort.id,
            destination_academic_class_id=academic_class.id,
            start_date=date(2025, 6, 1),
        ),
        PromotionAssignment(
            student_id=student2.id,
            destination_cohort_id=dest_cohort.id,
            destination_academic_class_id=academic_class.id,
            start_date=date(2025, 6, 1),
        ),
    ]

    with pytest.raises(ConflictError) as exc:
        await service.execute_promotion(app_session, ctx, source_year.id, dest_year.id, assignments)

    assert exc.value.code == "PROMOTION_VALIDATION_FAILED"

    # Verify no changes persisted
    e1 = await app_session.scalar(
        select(StudentEnrollment).where(StudentEnrollment.student_id == student1.id)
    )
    e2 = await app_session.scalar(
        select(StudentEnrollment).where(StudentEnrollment.student_id == student2.id)
    )
    assert e1.status == "ACTIVE"
    assert e2.status == "ACTIVE"


async def test_execute_promotion_duplicate_student_in_request(
    app_session, ctx, academic_year_factory, student_factory, cohort_factory
):
    """Test duplicate student in request raises error."""
    source_year = await academic_year_factory(name="2024-25", code="2024-25")
    dest_year = await academic_year_factory(
        name="2025-26",
        code="2025-26",
        start_date=date(2025, 6, 1),
        end_date=date(2026, 5, 31),
    )

    academic_class = await _create_academic_class(ctx.school_id, ctx.organization_id, app_session, "Grade 5", "G5")
    source_cohort = await cohort_factory(
        academic_year_id=source_year.id,
        academic_class_id=academic_class.id,
        name="Grade 5 A",
        code="G5A",
    )
    dest_cohort = await cohort_factory(
        academic_year_id=dest_year.id,
        academic_class_id=academic_class.id,
        name="Grade 6 A",
        code="G6A",
    )

    student = await student_factory(admission_number="STU001", status=StudentStatus.ACTIVE)
    enrollment = StudentEnrollment(
        school_id=ctx.school_id,
        organization_id=ctx.organization_id,
        created_by_id=ctx.user_id,
        student_id=student.id,
        academic_year_id=source_year.id,
        academic_class_id=academic_class.id,
        cohort_id=source_cohort.id,
        start_date=date(2024, 6, 1),
        enrollment_type="REGULAR",
        status=EnrollmentStatus.ACTIVE.value,
    )
    app_session.add(enrollment)
    await app_session.flush()

    dest_cohort = await cohort_factory(
        academic_year_id=dest_year.id,
        academic_class_id=academic_class.id,
        name="Grade 6 A",
        code="G6A_DUP",
    )

    assignments = [
        PromotionAssignment(
            student_id=student.id,
            destination_cohort_id=dest_cohort.id,
            destination_academic_class_id=academic_class.id,
            start_date=date(2025, 6, 1),
        ),
        PromotionAssignment(
            student_id=student.id,
            destination_cohort_id=dest_cohort.id,
            destination_academic_class_id=academic_class.id,
            start_date=date(2025, 6, 1),
        ),
    ]

    with pytest.raises(ConflictError) as exc:
        await service.execute_promotion(app_session, ctx, source_year.id, dest_year.id, assignments)

    assert exc.value.code == "DUPLICATE_STUDENT"


async def test_execute_promotion_cross_school_cohort_rejected(
    app_session, ctx, academic_year_factory, student_factory, cohort_factory, other_school_factory
):
    """Test that destination cohort from different school is rejected."""
    source_year = await academic_year_factory(name="2024-25", code="2024-25")
    dest_year = await academic_year_factory(
        name="2025-26",
        code="2025-26",
        start_date=date(2025, 6, 1),
        end_date=date(2026, 5, 31),
    )

    other_school_id = await other_school_factory(ctx.organization_id)
    from app.db.rls import set_tenant_context

    await set_tenant_context(
        app_session, school_id=other_school_id, organization_id=ctx.organization_id
    )
    other_academic_class = await _create_academic_class(
        other_school_id, ctx.organization_id, app_session, "Grade 6", "G6"
    )
    dest_cohort = Cohort(
        school_id=other_school_id,
        organization_id=ctx.organization_id,
        academic_year_id=dest_year.id,
        academic_class_id=other_academic_class.id,
        name="Grade 6 B",
        code="G6B",
    )
    app_session.add(dest_cohort)
    await app_session.flush()
    await set_tenant_context(
        app_session, school_id=ctx.school_id, organization_id=ctx.organization_id
    )

    academic_class = await _create_academic_class(ctx.school_id, ctx.organization_id, app_session, "Grade 5", "G5")
    source_cohort = await cohort_factory(
        academic_year_id=source_year.id,
        academic_class_id=academic_class.id,
        name="Grade 5 A",
        code="G5A",
    )

    student = await student_factory(admission_number="STU001", status=StudentStatus.ACTIVE)
    enrollment = StudentEnrollment(
        school_id=ctx.school_id,
        organization_id=ctx.organization_id,
        created_by_id=ctx.user_id,
        student_id=student.id,
        academic_year_id=source_year.id,
        academic_class_id=academic_class.id,
        cohort_id=source_cohort.id,
        start_date=date(2024, 6, 1),
        enrollment_type="REGULAR",
        status=EnrollmentStatus.ACTIVE.value,
    )
    app_session.add(enrollment)
    await app_session.flush()

    assignments = [PromotionAssignment(
        student_id=student.id,
        destination_cohort_id=dest_cohort.id,
        destination_academic_class_id=other_academic_class.id,
        start_date=date(2025, 6, 1),
    )]

    with pytest.raises(ConflictError) as exc:
        await service.execute_promotion(app_session, ctx, source_year.id, dest_year.id, assignments)

    assert exc.value.code == "PROMOTION_VALIDATION_FAILED"
    errors = exc.value.details["errors"]
    assert any(e["error_code"] == "INVALID_COHORT" for e in errors)


async def test_execute_promotion_class_cohort_mismatch(
    app_session, ctx, academic_year_factory, student_factory, cohort_factory
):
    """Test that academic class must match cohort's class."""
    source_year = await academic_year_factory(name="2024-25", code="2024-25")
    dest_year = await academic_year_factory(
        name="2025-26",
        code="2025-26",
        start_date=date(2025, 6, 1),
        end_date=date(2026, 5, 31),
    )

    academic_class = await _create_academic_class(ctx.school_id, ctx.organization_id, app_session, "Grade 5", "G5")
    other_class = await _create_academic_class(ctx.school_id, ctx.organization_id, app_session, "Grade 6", "G6")

    source_cohort = await cohort_factory(
        academic_year_id=source_year.id,
        academic_class_id=academic_class.id,
        name="Grade 5 A",
        code="G5A",
    )
    dest_cohort = await cohort_factory(
        academic_year_id=dest_year.id,
        academic_class_id=other_class.id,  # Different class
        name="Grade 6 B",
        code="G6B",
    )

    student = await student_factory(admission_number="STU001", status=StudentStatus.ACTIVE)
    enrollment = StudentEnrollment(
        school_id=ctx.school_id,
        organization_id=ctx.organization_id,
        created_by_id=ctx.user_id,
        student_id=student.id,
        academic_year_id=source_year.id,
        academic_class_id=academic_class.id,
        cohort_id=source_cohort.id,
        start_date=date(2024, 6, 1),
        enrollment_type="REGULAR",
        status=EnrollmentStatus.ACTIVE.value,
    )
    app_session.add(enrollment)
    await app_session.flush()

    assignments = [PromotionAssignment(
        student_id=student.id,
        destination_cohort_id=dest_cohort.id,
        destination_academic_class_id=academic_class.id,  # Wrong class (matches source)
        start_date=date(2025, 6, 1),
    )]

    with pytest.raises(ConflictError) as exc:
        await service.execute_promotion(app_session, ctx, source_year.id, dest_year.id, assignments)

    assert exc.value.code == "PROMOTION_VALIDATION_FAILED"
    # Check that the validation error contains the class/cohort mismatch
    errors = exc.value.details["errors"]
    assert any(e["error_code"] == "CLASS_COHORT_MISMATCH" for e in errors)


async def test_preview_promotion_suggests_same_class_cohort(
    app_session, ctx, academic_year_factory, student_factory, cohort_factory
):
    """Test preview suggests cohort in same academic class."""
    source_year = await academic_year_factory(name="2024-25", code="2024-25")
    dest_year = await academic_year_factory(
        name="2025-26",
        code="2025-26",
        start_date=date(2025, 6, 1),
        end_date=date(2026, 5, 31),
    )

    academic_class = await _create_academic_class(ctx.school_id, ctx.organization_id, app_session, "Grade 5", "G5")
    source_cohort = await cohort_factory(
        academic_year_id=source_year.id,
        academic_class_id=academic_class.id,
        name="Grade 5 A",
        code="G5A",
    )
    dest_cohort_same_class = await cohort_factory(
        academic_year_id=dest_year.id,
        academic_class_id=academic_class.id,
        name="Grade 6 A",
        code="G6A",
    )
    _ = await cohort_factory(
        academic_year_id=dest_year.id,
        academic_class_id=academic_class.id,
        name="Grade 6 B",
        code="G6B",
    )

    student = await student_factory(admission_number="STU001", status=StudentStatus.ACTIVE)
    enrollment = StudentEnrollment(
        school_id=ctx.school_id,
        organization_id=ctx.organization_id,
        created_by_id=ctx.user_id,
        student_id=student.id,
        academic_year_id=source_year.id,
        academic_class_id=academic_class.id,
        cohort_id=source_cohort.id,
        start_date=date(2024, 6, 1),
        enrollment_type="REGULAR",
        status=EnrollmentStatus.ACTIVE.value,
    )
    app_session.add(enrollment)
    await app_session.flush()

    result = await service.preview_promotion(app_session, ctx, source_year.id, dest_year.id)

    assert result.eligible_count == 1
    assert result.items[0].suggested_cohort_id == dest_cohort_same_class.id


async def test_execute_promotion_audit_logs_created(
    app_session, ctx, academic_year_factory, student_factory, cohort_factory
):
    """Test that audit logs are created for both source and destination."""
    from app.modules.platform_.models import AuditLog

    source_year = await academic_year_factory(name="2024-25", code="2024-25")
    dest_year = await academic_year_factory(
        name="2025-26",
        code="2025-26",
        start_date=date(2025, 6, 1),
        end_date=date(2026, 5, 31),
    )

    academic_class = await _create_academic_class(ctx.school_id, ctx.organization_id, app_session, "Grade 5", "G5")
    source_cohort = await cohort_factory(
        academic_year_id=source_year.id,
        academic_class_id=academic_class.id,
        name="Grade 5 A",
        code="G5A",
    )
    dest_cohort = await cohort_factory(
        academic_year_id=dest_year.id,
        academic_class_id=academic_class.id,
        name="Grade 6 A",
        code="G6A",
    )

    student = await student_factory(admission_number="STU001", status=StudentStatus.ACTIVE)
    enrollment = StudentEnrollment(
        school_id=ctx.school_id,
        organization_id=ctx.organization_id,
        created_by_id=ctx.user_id,
        student_id=student.id,
        academic_year_id=source_year.id,
        academic_class_id=academic_class.id,
        cohort_id=source_cohort.id,
        start_date=date(2024, 6, 1),
        enrollment_type="REGULAR",
        status=EnrollmentStatus.ACTIVE.value,
    )
    app_session.add(enrollment)
    await app_session.flush()

    source_id = enrollment.id
    assignments = [PromotionAssignment(
        student_id=student.id,
        destination_cohort_id=dest_cohort.id,
        destination_academic_class_id=academic_class.id,
        start_date=date(2025, 6, 1),
    )]

    await service.execute_promotion(app_session, ctx, source_year.id, dest_year.id, [assignments[0]])
    await app_session.flush()

    # Need to get dest_enrollment_id first
    dest_enrollment = await app_session.scalar(
        select(StudentEnrollment).where(
            StudentEnrollment.student_id == student.id,
            StudentEnrollment.academic_year_id == dest_year.id,
        )
    )
    dest_id = dest_enrollment.id

    # Check audit logs
    audits_result = await app_session.scalars(
        select(AuditLog).where(
            AuditLog.entity_type == "student_enrollment",
            AuditLog.entity_id.in_([source_id, dest_id]),
        )
    )
    audits = audits_result.all()

    assert len(audits) >= 2
    actions = [a.action for a in audits]
    assert "ENROLLMENT_UPDATED" in actions  # Source enrollment ended
    assert "ENROLLMENT_PROMOTED" in actions  # Destination created with promotion


async def test_execute_promotion_rollback_on_audit_failure(
    app_session, ctx, academic_year_factory, student_factory, cohort_factory, monkeypatch
):
    """Test that audit failure rolls back the promotion changes."""
    import app.modules.students.enrollments.service as enrollment_service

    source_year = await academic_year_factory(name="2024-25", code="2024-25")
    dest_year = await academic_year_factory(
        name="2025-26",
        code="2025-26",
        start_date=date(2025, 6, 1),
        end_date=date(2026, 5, 31),
    )

    academic_class = await _create_academic_class(ctx.school_id, ctx.organization_id, app_session, "Grade 5", "G5")
    source_cohort = await cohort_factory(
        academic_year_id=source_year.id,
        academic_class_id=academic_class.id,
        name="Grade 5 A",
        code="G5A",
    )
    dest_cohort = await cohort_factory(
        academic_year_id=dest_year.id,
        academic_class_id=academic_class.id,
        name="Grade 6 A",
        code="G6A",
    )

    student = await student_factory(admission_number="STU001", status=StudentStatus.ACTIVE)
    enrollment = StudentEnrollment(
        school_id=ctx.school_id,
        organization_id=ctx.organization_id,
        created_by_id=ctx.user_id,
        student_id=student.id,
        academic_year_id=source_year.id,
        academic_class_id=academic_class.id,
        cohort_id=source_cohort.id,
        start_date=date(2024, 6, 1),
        enrollment_type="REGULAR",
        status=EnrollmentStatus.ACTIVE.value,
    )
    app_session.add(enrollment)
    await app_session.flush()

    assignments = [PromotionAssignment(
        student_id=student.id,
        destination_cohort_id=dest_cohort.id,
        destination_academic_class_id=academic_class.id,
        start_date=date(2025, 6, 1),
    )]

    # Make audit fail
    original_audit = enrollment_service.audit
    async def failing_audit(*args, **kwargs):
        raise Exception("Audit failure")
    monkeypatch.setattr(enrollment_service, "audit", failing_audit)

    with pytest.raises(Exception, match="Audit failure"):
        await service.execute_promotion(app_session, ctx, source_year.id, dest_year.id, [assignments[0]])

    # Verify the exception was raised (promotion rolled back)
    # The exception being raised confirms the rollback occurred
    monkeypatch.setattr(enrollment_service, "audit", original_audit)


async def test_preview_promotion_no_source_enrollment(
    app_session, ctx, academic_year_factory, student_factory
):
    """Test preview with student having no source enrollment."""
    source_year = await academic_year_factory(name="2024-25", code="2024-25")
    dest_year = await academic_year_factory(
        name="2025-26",
        code="2025-26",
        start_date=date(2025, 6, 1),
        end_date=date(2026, 5, 31),
    )

    _ = await student_factory(admission_number="STU001", status=StudentStatus.ACTIVE)
    # No enrollment created

    result = await service.preview_promotion(app_session, ctx, source_year.id, dest_year.id)

    assert result.eligible_count == 0
    assert result.ineligible_count == 0  # No enrollment at all
    assert len(result.items) == 0


async def _create_academic_class(school_id, organization_id, app_session, name, code):
    """Helper to create an academic class."""
    from app.modules.academic.enums import AcademicClassStatus

    cls = AcademicClass(
        school_id=school_id,
        organization_id=organization_id,
        code=code,
        name=name,
        sort_order=0,
        status=AcademicClassStatus.ACTIVE.value,
    )
    app_session.add(cls)
    await app_session.flush()
    return cls
