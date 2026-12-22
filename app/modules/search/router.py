"""Global search across students and teachers."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, or_, select

from app.core.authz import require
from app.core.context import RequestContext
from app.core.permissions import DataScope
from app.db.session import SessionDep
from app.modules.people.models import Person
from app.modules.search.permissions import P_SEARCH_GLOBAL_READ
from app.modules.students.models import Student, StudentEnrollment, StudentGuardian
from app.modules.teachers.enums import AssignmentStatus
from app.modules.teachers.models import Teacher, TeacherAssignment

router = APIRouter(tags=["Search"])


class StudentSearchResult(BaseModel):
    id: str
    admission_number: str
    first_name: str
    last_name: str
    status: str


class TeacherSearchResult(BaseModel):
    id: str
    employee_id: str | None
    first_name: str
    last_name: str
    status: str


class GlobalSearchResponse(BaseModel):
    students: list[StudentSearchResult]
    teachers: list[TeacherSearchResult]
    offset: int = 0
    limit: int = 20
    has_more_students: bool = False
    has_more_teachers: bool = False


def _escaped_term(q: str) -> str:
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _scope_filters(ctx: RequestContext, scope: DataScope) -> tuple[list, list]:
    student_filters: list = []
    teacher_filters: list = []

    if scope is DataScope.PLATFORM:
        return student_filters, teacher_filters

    if scope is DataScope.ORGANIZATION:
        if ctx.organization_id is None:
            return [False], [False]
        student_filters.append(Student.organization_id == ctx.organization_id)
        teacher_filters.append(Teacher.organization_id == ctx.organization_id)
        return student_filters, teacher_filters

    school_ids = {ctx.school_id} if ctx.school_id else set(ctx.accessible_school_ids)
    if scope is DataScope.SCHOOL:
        if not school_ids:
            return [False], [False]
        student_filters.append(Student.school_id.in_(school_ids))
        teacher_filters.append(Teacher.school_id.in_(school_ids))
        return student_filters, teacher_filters

    if ctx.person_id is None:
        return [False], [False]
    if ctx.organization_id is not None:
        student_filters.append(Student.organization_id == ctx.organization_id)
        teacher_filters.append(Teacher.organization_id == ctx.organization_id)
    if school_ids:
        student_filters.append(Student.school_id.in_(school_ids))
        teacher_filters.append(Teacher.school_id.in_(school_ids))

    if scope is DataScope.OWN:
        guardian_student_ids = select(StudentGuardian.student_id).where(
            StudentGuardian.guardian_person_id == ctx.person_id
        )
        student_filters.append(
            or_(Student.person_id == ctx.person_id, Student.id.in_(guardian_student_ids))
        )
        teacher_filters.append(Teacher.person_id == ctx.person_id)
        return student_filters, teacher_filters

    teacher_ids = select(Teacher.id).where(Teacher.person_id == ctx.person_id)
    if school_ids:
        teacher_ids = teacher_ids.where(Teacher.school_id.in_(school_ids))
    assigned_cohort_ids = select(TeacherAssignment.cohort_id).where(
        TeacherAssignment.teacher_id.in_(teacher_ids),
        TeacherAssignment.status == AssignmentStatus.ACTIVE.value,
    )
    assigned_student_ids = select(StudentEnrollment.student_id).where(
        StudentEnrollment.cohort_id.in_(assigned_cohort_ids)
    )
    student_filters.append(Student.id.in_(assigned_student_ids))
    teacher_filters.append(Teacher.id.in_(teacher_ids))
    return student_filters, teacher_filters


@router.get("/search", response_model=GlobalSearchResponse)
async def global_search(
    q: str = Query(min_length=2, max_length=100),
    limit: int = Query(default=20, le=50),
    offset: int = Query(default=0, ge=0, le=1000),
    session: SessionDep = None,
    ctx: RequestContext = Depends(require(P_SEARCH_GLOBAL_READ, DataScope.OWN)),
):
    """Search across students and teachers within the caller's data scope."""
    scope = ctx.effective_scope_for(P_SEARCH_GLOBAL_READ.code)
    if scope is None:
        return GlobalSearchResponse(
            students=[],
            teachers=[],
            offset=offset,
            limit=limit,
        )

    search_term = _escaped_term(q)
    student_filters, teacher_filters = _scope_filters(ctx, scope)

    match_filter = or_(
        func.coalesce(Person.first_name, "").ilike(search_term, escape="\\"),
        func.coalesce(Person.last_name, "").ilike(search_term, escape="\\"),
        func.lower(func.coalesce(Person.first_name, "") + " " + func.coalesce(Person.last_name, ""))
        == q.lower(),
    )

    students_stmt = (
        select(Student, Person)
        .join(Person, Student.person_id == Person.id)
        .where(
            *student_filters,
            Student.deleted_at.is_(None),
            or_(
                match_filter,
                Student.admission_number.ilike(search_term, escape="\\"),
            ),
        )
        .offset(offset)
        .limit(limit + 1)
    )

    students_result = await session.execute(students_stmt)
    students_rows = list(students_result.all())
    has_more_students = len(students_rows) > limit
    if has_more_students:
        students_rows = students_rows[:limit]

    teachers_stmt = (
        select(Teacher, Person)
        .join(Person, Teacher.person_id == Person.id)
        .where(
            *teacher_filters,
            Teacher.deleted_at.is_(None),
            or_(
                match_filter,
                Teacher.employee_number.ilike(search_term, escape="\\"),
            ),
        )
        .offset(offset)
        .limit(limit + 1)
    )

    teachers_result = await session.execute(teachers_stmt)
    teachers_rows = list(teachers_result.all())
    has_more_teachers = len(teachers_rows) > limit
    if has_more_teachers:
        teachers_rows = teachers_rows[:limit]

    def _student_item(student: Student, person: Person) -> StudentSearchResult:
        return StudentSearchResult(
            id=student.id,
            admission_number=student.admission_number,
            status=student.status,
            first_name=person.first_name,
            last_name=person.last_name,
        )

    def _teacher_item(teacher: Teacher, person: Person) -> TeacherSearchResult:
        return TeacherSearchResult(
            id=teacher.id,
            employee_id=teacher.employee_number,
            status=teacher.status,
            first_name=person.first_name,
            last_name=person.last_name,
        )

    return GlobalSearchResponse(
        students=[_student_item(s, p) for s, p in students_rows],
        teachers=[_teacher_item(t, p) for t, p in teachers_rows],
        offset=offset,
        limit=limit,
        has_more_students=has_more_students,
        has_more_teachers=has_more_teachers,
    )
