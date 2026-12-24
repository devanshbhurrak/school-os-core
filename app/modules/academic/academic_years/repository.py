"""AcademicYear data access — school-scoped."""
from __future__ import annotations

from datetime import date

from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import CursorPage, CursorParams
from app.db.repository import paginate_cursor
from app.modules.academic.enums import AcademicTermStatus, AcademicYearStatus
from app.modules.academic.models import AcademicTerm, AcademicYear, Cohort
from app.modules.attendance.enums import AttendanceSessionStatus
from app.modules.attendance.models import AttendanceSession
from app.modules.bulk_import.enums import ImportJobStatus
from app.modules.bulk_import.models import ImportJob
from app.modules.students.enums import EnrollmentStatus, StudentStatus
from app.modules.students.models import Student, StudentEnrollment
from app.modules.teachers.models import TeacherAssignment
from app.modules.timetables.enums import TimetableStatus
from app.modules.timetables.models import Timetable


async def lock_year_writes(session: AsyncSession, school_id: str) -> None:
    """Serialize academic-year date/state writes for one school.

    The exclusion constraint is the final integrity backstop, but without this
    transaction-scoped advisory lock two concurrent overlapping writes can
    deadlock while inserting GiST index entries. Serializing per school makes
    the application overlap check reliable under concurrency.
    """
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:school_id)::bigint)"),
        {"school_id": school_id},
    )


async def get_by_id(session: AsyncSession, school_id: str, year_id: str) -> AcademicYear | None:
    stmt = select(AcademicYear).where(
        AcademicYear.id == year_id,
        AcademicYear.school_id == school_id,
        AcademicYear.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def get_by_id_for_update(
    session: AsyncSession, school_id: str, year_id: str
) -> AcademicYear | None:
    stmt = (
        select(AcademicYear)
        .where(
            AcademicYear.id == year_id,
            AcademicYear.school_id == school_id,
            AcademicYear.deleted_at.is_(None),
        )
        .with_for_update()
    )
    return (await session.scalars(stmt)).first()


async def get_by_code(session: AsyncSession, school_id: str, code: str) -> AcademicYear | None:
    stmt = select(AcademicYear).where(
        AcademicYear.school_id == school_id,
        func.lower(AcademicYear.code) == code.lower(),
        AcademicYear.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def get_active(
    session: AsyncSession,
    school_id: str,
    *,
    exclude_id: str | None = None,
) -> AcademicYear | None:
    stmt = select(AcademicYear).where(
        AcademicYear.school_id == school_id,
        AcademicYear.status == AcademicYearStatus.ACTIVE.value,
        AcademicYear.deleted_at.is_(None),
    )
    if exclude_id is not None:
        stmt = stmt.where(AcademicYear.id != exclude_id)
    return (await session.scalars(stmt)).first()


async def get_overlapping(
    session: AsyncSession,
    school_id: str,
    start_date: date,
    end_date: date,
    *,
    exclude_id: str | None = None,
) -> AcademicYear | None:
    stmt = select(AcademicYear).where(
        AcademicYear.school_id == school_id,
        AcademicYear.deleted_at.is_(None),
        AcademicYear.start_date < end_date,
        AcademicYear.end_date > start_date,
    )
    if exclude_id is not None:
        stmt = stmt.where(AcademicYear.id != exclude_id)
    return (await session.scalars(stmt)).first()


async def list_academic_years(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
) -> CursorPage[AcademicYear]:
    stmt = select(AcademicYear).where(
        AcademicYear.school_id == school_id,
        AcademicYear.deleted_at.is_(None),
    )
    return await paginate_cursor(session, stmt, params, model=AcademicYear)


# ---------------------------------------------------------------------------
# Closure validation counts/samples (all school + academic-year scoped)
# ---------------------------------------------------------------------------


async def _count_and_sample(
    session: AsyncSession, stmt, *, sample_limit: int = 5
) -> tuple[int, list[str]]:
    total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    sample = list((await session.scalars(stmt.limit(sample_limit))).all())
    return int(total or 0), sample


async def draft_attendance_sessions(
    session: AsyncSession, school_id: str, year_id: str
) -> tuple[int, list[str]]:
    stmt = select(AttendanceSession.id).where(
        AttendanceSession.school_id == school_id,
        AttendanceSession.academic_year_id == year_id,
        AttendanceSession.status == AttendanceSessionStatus.DRAFT.value,
    )
    return await _count_and_sample(session, stmt)


async def active_enrollments(
    session: AsyncSession, school_id: str, year_id: str
) -> tuple[int, list[str]]:
    stmt = select(StudentEnrollment.id).where(
        StudentEnrollment.school_id == school_id,
        StudentEnrollment.academic_year_id == year_id,
        StudentEnrollment.status == EnrollmentStatus.ACTIVE.value,
    )
    return await _count_and_sample(session, stmt)


async def enrollment_year_mismatches(
    session: AsyncSession, school_id: str, year_id: str
) -> tuple[int, list[str]]:
    stmt = (
        select(StudentEnrollment.id)
        .join(Cohort, Cohort.id == StudentEnrollment.cohort_id)
        .where(
            StudentEnrollment.school_id == school_id,
            StudentEnrollment.academic_year_id == year_id,
            Cohort.academic_year_id != year_id,
        )
    )
    return await _count_and_sample(session, stmt)


async def enrollment_class_mismatches(
    session: AsyncSession, school_id: str, year_id: str
) -> tuple[int, list[str]]:
    stmt = (
        select(StudentEnrollment.id)
        .join(Cohort, Cohort.id == StudentEnrollment.cohort_id)
        .where(
            StudentEnrollment.school_id == school_id,
            StudentEnrollment.academic_year_id == year_id,
            StudentEnrollment.academic_class_id != Cohort.academic_class_id,
        )
    )
    return await _count_and_sample(session, stmt)


async def enrollment_deleted_cohorts(
    session: AsyncSession, school_id: str, year_id: str
) -> tuple[int, list[str]]:
    stmt = (
        select(StudentEnrollment.id)
        .join(Cohort, Cohort.id == StudentEnrollment.cohort_id)
        .where(
            StudentEnrollment.school_id == school_id,
            StudentEnrollment.academic_year_id == year_id,
            Cohort.deleted_at.is_not(None),
        )
    )
    return await _count_and_sample(session, stmt)


async def enrollment_invalid_dates(
    session: AsyncSession,
    school_id: str,
    year_id: str,
    year_start: date,
    year_end: date,
) -> tuple[int, list[str]]:
    end_date = StudentEnrollment.end_date
    stmt = select(StudentEnrollment.id).where(
        StudentEnrollment.school_id == school_id,
        StudentEnrollment.academic_year_id == year_id,
        or_(
            end_date.is_not(None) & (end_date < StudentEnrollment.start_date),
            StudentEnrollment.start_date < year_start,
            StudentEnrollment.start_date > year_end,
            end_date.is_not(None) & (end_date < year_start),
            end_date.is_not(None) & (end_date > year_end),
        ),
    )
    return await _count_and_sample(session, stmt)


async def enrollment_student_status_mismatches(
    session: AsyncSession, school_id: str, year_id: str
) -> tuple[int, list[str]]:
    stmt = (
        select(StudentEnrollment.id)
        .join(Student, Student.id == StudentEnrollment.student_id)
        .where(
            StudentEnrollment.school_id == school_id,
            StudentEnrollment.academic_year_id == year_id,
            StudentEnrollment.status == EnrollmentStatus.ACTIVE.value,
            or_(
                Student.status != StudentStatus.ACTIVE.value,
                Student.deleted_at.is_not(None),
            ),
        )
    )
    return await _count_and_sample(session, stmt)


async def draft_timetables(
    session: AsyncSession, school_id: str, year_id: str
) -> tuple[int, list[str]]:
    stmt = select(Timetable.id).where(
        Timetable.school_id == school_id,
        Timetable.academic_year_id == year_id,
        Timetable.status == TimetableStatus.DRAFT.value,
        Timetable.deleted_at.is_(None),
    )
    return await _count_and_sample(session, stmt)


async def teacher_assignment_year_mismatches(
    session: AsyncSession, school_id: str, year_id: str
) -> tuple[int, list[str]]:
    stmt = (
        select(TeacherAssignment.id)
        .join(Cohort, Cohort.id == TeacherAssignment.cohort_id)
        .where(
            TeacherAssignment.school_id == school_id,
            TeacherAssignment.academic_year_id == year_id,
            Cohort.academic_year_id != year_id,
        )
    )
    return await _count_and_sample(session, stmt)


async def active_terms(
    session: AsyncSession, school_id: str, year_id: str
) -> tuple[int, list[str]]:
    stmt = select(AcademicTerm.id).where(
        AcademicTerm.school_id == school_id,
        AcademicTerm.academic_year_id == year_id,
        AcademicTerm.status == AcademicTermStatus.ACTIVE.value,
        AcademicTerm.deleted_at.is_(None),
    )
    return await _count_and_sample(session, stmt)


async def pending_import_jobs(session: AsyncSession, school_id: str) -> tuple[int, list[str]]:
    stmt = select(ImportJob.id).where(
        ImportJob.school_id == school_id,
        ImportJob.status.in_(
            [ImportJobStatus.PENDING.value, ImportJobStatus.PROCESSING.value]
        ),
    )
    return await _count_and_sample(session, stmt)
