"""Audience validation, resolution and preview for announcements.

Targeting rules are resolved on the server from authenticated school data.
Client-supplied identifiers are validated to belong to the active school; they
never grant access.

Supported target types (PRD §26):
* SCHOOL  — every active member of the school
* CLASS   — students enrolled in the academic class (effective-dated) and their active guardians
* COHORT  — students enrolled in the section and their active guardians
* ROLE    — active school members holding any listed role code
* STUDENT — one student's own account and their active guardians

Resolution is date-aware: only ACTIVE enrolments effective on the publication
date are used, so former students and unrelated guardians are not notified.
"""
from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import and_, delete, distinct, exists, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext
from app.core.errors import InvalidRequestError, NotFoundError
from app.db.types import gen_ulid
from app.modules.announcements.enums import AnnouncementStatus, AnnouncementTargetType
from app.modules.announcements.models import (
    Announcement,
    AnnouncementRecipient,
    AnnouncementTarget,
)
from app.modules.announcements.schemas import AnnouncementTargetCreate
from app.modules.iam.enums import MembershipStatus, RoleScopeLevel
from app.modules.iam.models import Membership, MembershipRole, Role, User

_MANAGEMENT_PERMISSIONS = (
    "announcements.announcement.create",
    "announcements.announcement.update",
    "announcements.announcement.publish",
    "announcements.announcement.schedule",
    "announcements.announcement.archive",
    "announcements.announcement.delete",
)


def is_manager(ctx: RequestContext) -> bool:
    """True when the caller may manage announcements (not just read the feed)."""
    return any(ctx.has_permission(code) for code in _MANAGEMENT_PERMISSIONS)


def _today() -> date:
    return datetime.now(UTC).date()


async def validate_targets(
    session: AsyncSession,
    *,
    school_id: str,
    organization_id: str,
    targets: list[AnnouncementTargetCreate],
) -> list[AnnouncementTargetCreate]:
    """Validate every target belongs to the active school/organization."""
    from app.modules.academic.models import AcademicClass, Cohort
    from app.modules.students.models import Student

    seen: set[tuple[str, str | None]] = set()
    normalized: list[AnnouncementTargetCreate] = []
    for raw in targets:
        ttype = AnnouncementTargetType(raw.target_type)
        target_id = raw.target_id.strip() if isinstance(raw.target_id, str) else raw.target_id
        if target_id == "":
            target_id = None

        if ttype == AnnouncementTargetType.SCHOOL:
            if target_id is not None:
                raise InvalidRequestError(
                    "A SCHOOL target must not include a target_id.",
                    code="ANNOUNCEMENT_INVALID_TARGET",
                )
        else:
            if not target_id:
                raise InvalidRequestError(
                    f"A target_id is required for {ttype.value} targets.",
                    code="ANNOUNCEMENT_INVALID_TARGET",
                )

        key = (ttype.value, target_id)
        if key in seen:
            raise InvalidRequestError(
                "Duplicate announcement targets are not allowed.",
                code="ANNOUNCEMENT_DUPLICATE_TARGET",
            )
        seen.add(key)

        if ttype == AnnouncementTargetType.CLASS:
            row = await session.scalar(
                select(AcademicClass.id).where(
                    AcademicClass.id == target_id,
                    AcademicClass.school_id == school_id,
                    AcademicClass.deleted_at.is_(None),
                )
            )
            if row is None:
                raise NotFoundError(
                    "The target class was not found in this school.",
                    code="ANNOUNCEMENT_TARGET_NOT_FOUND",
                )
        elif ttype == AnnouncementTargetType.COHORT:
            row = await session.scalar(
                select(Cohort.id).where(
                    Cohort.id == target_id,
                    Cohort.school_id == school_id,
                    Cohort.deleted_at.is_(None),
                )
            )
            if row is None:
                raise NotFoundError(
                    "The target section was not found in this school.",
                    code="ANNOUNCEMENT_TARGET_NOT_FOUND",
                )
        elif ttype == AnnouncementTargetType.ROLE:
            target_id = target_id.upper()
            row = await session.scalar(
                select(Role.id).where(
                    Role.code == target_id,
                    Role.deleted_at.is_(None),
                    or_(Role.organization_id.is_(None), Role.organization_id == organization_id),
                    Role.scope_level != RoleScopeLevel.PLATFORM.value,
                )
            )
            if row is None:
                raise InvalidRequestError(
                    "The target role is not a valid school audience.",
                    code="ANNOUNCEMENT_INVALID_TARGET",
                )
        elif ttype == AnnouncementTargetType.STUDENT:
            row = await session.scalar(
                select(Student.id).where(
                    Student.id == target_id,
                    Student.school_id == school_id,
                    Student.deleted_at.is_(None),
                )
            )
            if row is None:
                raise NotFoundError(
                    "The target student was not found in this school.",
                    code="ANNOUNCEMENT_TARGET_NOT_FOUND",
                )

        normalized.append(AnnouncementTargetCreate(target_type=ttype, target_id=target_id))
    return normalized


def _active_school_user_ids_stmt(*, organization_id: str, school_id: str, as_of: date):
    return (
        select(distinct(Membership.user_id))
        .join(User, User.id == Membership.user_id)
        .where(
            Membership.organization_id == organization_id,
            Membership.status == MembershipStatus.ACTIVE.value,
            User.status == "ACTIVE",
            User.deleted_at.is_(None),
            or_(Membership.school_id == school_id, Membership.school_id.is_(None)),
            or_(Membership.start_date.is_(None), Membership.start_date <= as_of),
            or_(Membership.end_date.is_(None), Membership.end_date >= as_of),
        )
    )


async def _student_ids_for_targets(
    session: AsyncSession,
    *,
    school_id: str,
    targets: list[tuple[str, str | None]],
    as_of: date,
) -> set[str]:
    from app.modules.academic.models import Cohort
    from app.modules.students.enums import EnrollmentStatus, StudentStatus
    from app.modules.students.models import Student, StudentEnrollment

    student_ids: set[str] = set()
    for ttype, target_id in targets:
        if ttype == AnnouncementTargetType.STUDENT.value and target_id:
            row = await session.scalar(
                select(Student.id).where(
                    Student.id == target_id,
                    Student.school_id == school_id,
                    Student.status == StudentStatus.ACTIVE.value,
                    Student.deleted_at.is_(None),
                )
            )
            if row:
                student_ids.add(row)
        elif ttype in (
            AnnouncementTargetType.CLASS.value,
            AnnouncementTargetType.COHORT.value,
        ) and target_id:
            stmt = (
                select(distinct(StudentEnrollment.student_id))
                .join(Student, Student.id == StudentEnrollment.student_id)
                .where(
                    StudentEnrollment.school_id == school_id,
                    StudentEnrollment.status == EnrollmentStatus.ACTIVE.value,
                    StudentEnrollment.start_date <= as_of,
                    or_(
                        StudentEnrollment.end_date.is_(None),
                        StudentEnrollment.end_date >= as_of,
                    ),
                    Student.status == StudentStatus.ACTIVE.value,
                    Student.deleted_at.is_(None),
                )
            )
            if ttype == AnnouncementTargetType.COHORT.value:
                stmt = stmt.where(StudentEnrollment.cohort_id == target_id)
            else:
                stmt = stmt.join(Cohort, Cohort.id == StudentEnrollment.cohort_id).where(
                    Cohort.school_id == school_id,
                    Cohort.academic_class_id == target_id,
                )
            student_ids.update((await session.scalars(stmt)).all())
    return student_ids


async def _student_related_user_ids(
    session: AsyncSession,
    *,
    school_id: str,
    organization_id: str,
    student_ids: set[str],
    active_user_ids: set[str],
) -> set[str]:
    """Student accounts plus active guardian accounts for the given students."""
    if not student_ids:
        return set()
    from app.modules.parents.models import Parent, StudentParent
    from app.modules.students.models import Student, StudentGuardian

    person_ids: set[str] = set()
    # Student's own user account.
    student_person_ids = (await session.scalars(
        select(Student.person_id).where(
            Student.id.in_(student_ids),
            Student.school_id == school_id,
        )
    )).all()
    person_ids.update(student_person_ids)
    # Guardians recorded via StudentGuardian.
    guardian_person_ids = (await session.scalars(
        select(distinct(StudentGuardian.guardian_person_id)).where(
            StudentGuardian.school_id == school_id,
            StudentGuardian.student_id.in_(student_ids),
        )
    )).all()
    person_ids.update(guardian_person_ids)
    # Parents linked via Parent/StudentParent.
    parent_person_ids = (await session.scalars(
        select(distinct(Parent.person_id))
        .join(StudentParent, StudentParent.parent_id == Parent.id)
        .where(
            StudentParent.school_id == school_id,
            StudentParent.student_id.in_(student_ids),
            Parent.deleted_at.is_(None),
        )
    )).all()
    person_ids.update(parent_person_ids)

    if not person_ids:
        return set()
    user_ids = set((await session.scalars(
        select(User.id).where(
            User.person_id.in_(person_ids),
            User.status == "ACTIVE",
            User.deleted_at.is_(None),
        )
    )).all())
    return user_ids & active_user_ids


async def resolve_recipient_ids(
    session: AsyncSession,
    *,
    organization_id: str,
    school_id: str,
    targets: list[dict[str, Any]] | list[AnnouncementTargetCreate],
    as_of: date | None = None,
) -> list[str]:
    """Resolve deduplicated recipient user ids for the target rules."""
    as_of = as_of or _today()
    normalized: list[tuple[str, str | None]] = []
    for t in targets:
        if isinstance(t, AnnouncementTargetCreate):
            ttype, tid = t.target_type.value, t.target_id
        else:
            ttype = str(t.get("target_type") or "").upper()
            tid = t.get("target_id")
            if tid is not None:
                tid = str(tid)
        normalized.append((ttype, tid))

    active_user_ids = set((await session.scalars(
        _active_school_user_ids_stmt(
            organization_id=organization_id, school_id=school_id, as_of=as_of
        )
    )).all())

    if not normalized or any(ttype == AnnouncementTargetType.SCHOOL.value for ttype, _ in normalized):
        return sorted(active_user_ids)

    recipients: set[str] = set()

    role_codes = {
        (tid or "").upper()
        for ttype, tid in normalized
        if ttype == AnnouncementTargetType.ROLE.value and tid
    }
    if role_codes:
        role_stmt = (
            select(distinct(Membership.user_id))
            .join(User, User.id == Membership.user_id)
            .join(MembershipRole, MembershipRole.membership_id == Membership.id)
            .join(Role, Role.id == MembershipRole.role_id)
            .where(
                Membership.organization_id == organization_id,
                Membership.status == MembershipStatus.ACTIVE.value,
                User.status == "ACTIVE",
                User.deleted_at.is_(None),
                or_(Membership.school_id == school_id, Membership.school_id.is_(None)),
                or_(Membership.start_date.is_(None), Membership.start_date <= as_of),
                or_(Membership.end_date.is_(None), Membership.end_date >= as_of),
                Role.code.in_(role_codes),
                or_(Role.organization_id.is_(None), Role.organization_id == organization_id),
            )
        )
        recipients.update(
            set((await session.scalars(role_stmt)).all()) & active_user_ids
        )

    student_ids = await _student_ids_for_targets(
        session, school_id=school_id, targets=normalized, as_of=as_of
    )
    recipients.update(
        await _student_related_user_ids(
            session,
            school_id=school_id,
            organization_id=organization_id,
            student_ids=student_ids,
            active_user_ids=active_user_ids,
        )
    )
    return sorted(recipients)


async def preview_audience(
    session: AsyncSession,
    *,
    organization_id: str,
    school_id: str,
    targets: list[AnnouncementTargetCreate],
) -> dict[str, Any]:
    """Return recipient counts and a small sample without exposing contact data."""
    from app.modules.people.models import Person

    normalized_dicts = [
        {"target_type": t.target_type.value, "target_id": t.target_id} for t in targets
    ]
    resolved = await resolve_recipient_ids(
        session,
        organization_id=organization_id,
        school_id=school_id,
        targets=targets,
    )
    total = len(resolved)

    by_target: list[dict[str, Any]] = []
    union_ids: set[str] = set()
    for t in targets:
        rule_ids = set(await resolve_recipient_ids(
            session,
            organization_id=organization_id,
            school_id=school_id,
            targets=[t],
        ))
        union_ids.update(rule_ids)
        by_target.append({
            "target_type": t.target_type.value,
            "target_id": t.target_id,
            "recipient_count": len(rule_ids),
        })
    if not normalized_dicts:
        by_target = [
            {"target_type": "SCHOOL", "target_id": None, "recipient_count": total}
        ]

    # Role breakdown across resolved recipients (active memberships in school).
    role_breakdown: dict[str, int] = {}
    if resolved:
        role_rows = (await session.execute(
            select(Role.code, Membership.user_id).distinct()
            .join(MembershipRole, MembershipRole.role_id == Role.id)
            .join(Membership, Membership.id == MembershipRole.membership_id)
            .where(
                Membership.organization_id == organization_id,
                Membership.school_id.in_([school_id, None]),
                Membership.status == MembershipStatus.ACTIVE.value,
                Membership.user_id.in_(resolved),
            )
        )).all()
        per_role: dict[str, set[str]] = {}
        for code, user_id in role_rows:
            per_role.setdefault(code, set()).add(user_id)
        role_breakdown = {code: len(users) for code, users in sorted(per_role.items())}

    sample: list[dict[str, str | None]] = []
    if resolved:
        sample_rows = (await session.execute(
            select(User.id, User.email, Person.first_name, Person.last_name)
            .outerjoin(Person, Person.id == User.person_id)
            .where(User.id.in_(resolved[:20]))
        )).all()
        for user_id, email, first, last in sample_rows:
            name = " ".join(filter(None, [first, last])) or None
            sample.append({
                "user_id": user_id,
                "display_name": name or email or user_id,
            })

    return {
        "total_recipients": total,
        "by_target": by_target,
        "by_role": role_breakdown,
        "sample_recipients": sample,
    }


async def snapshot_recipients(
    session: AsyncSession,
    *,
    announcement: Announcement,
    targets: list[dict[str, Any]] | list[AnnouncementTargetCreate],
    as_of: date | None = None,
) -> list[str]:
    """Resolve and persist the recipient snapshot; returns the user ids."""
    user_ids = await resolve_recipient_ids(
        session,
        organization_id=announcement.organization_id,
        school_id=announcement.school_id,
        targets=targets,
        as_of=as_of,
    )
    if not user_ids:
        return []
    rows = [
        {
            "id": gen_ulid(),
            "announcement_id": announcement.id,
            "user_id": user_id,
            "school_id": announcement.school_id,
            "organization_id": announcement.organization_id,
        }
        for user_id in user_ids
    ]
    for start in range(0, len(rows), 500):
        chunk = rows[start:start + 500]
        stmt = pg_insert(AnnouncementRecipient).values(chunk)
        stmt = stmt.on_conflict_do_nothing(
            index_elements=["announcement_id", "user_id"]
        )
        await session.execute(stmt)
    return user_ids


async def recipient_user_ids(session: AsyncSession, announcement_id: str) -> list[str]:
    return list((await session.scalars(
        select(AnnouncementRecipient.user_id).where(
            AnnouncementRecipient.announcement_id == announcement_id
        )
    )).all())


async def can_view_announcement(
    session: AsyncSession,
    ctx: RequestContext,
    announcement: Announcement,
) -> bool:
    """Authoritative visibility check for a single announcement."""
    if ctx.school_id is None or announcement.school_id != ctx.school_id:
        return False
    if is_manager(ctx):
        return True
    if announcement.status != AnnouncementStatus.PUBLISHED.value:
        return False
    now = datetime.now(UTC)
    if announcement.expires_at is not None and announcement.expires_at <= now:
        return False

    is_recipient = await session.scalar(
        select(AnnouncementRecipient.id).where(
            AnnouncementRecipient.announcement_id == announcement.id,
            AnnouncementRecipient.user_id == ctx.user_id,
        )
    )
    if is_recipient is not None:
        return True

    # Legacy announcements published before recipient snapshots existed:
    # only allow untargeted / school-wide ones; never guess targeted audiences.
    has_snapshot = await session.scalar(
        select(AnnouncementRecipient.id).where(
            AnnouncementRecipient.announcement_id == announcement.id
        ).limit(1)
    )
    if has_snapshot is not None:
        return False
    target_rows = list((await session.scalars(
        select(AnnouncementTarget).where(
            AnnouncementTarget.announcement_id == announcement.id
        )
    )).all())
    if not target_rows:
        return True
    return all(t.target_type == AnnouncementTargetType.SCHOOL.value for t in target_rows)


def visibility_filter_for_user(user_id: str):
    """SQL predicate for feed/list visibility of published announcements."""
    now = datetime.now(UTC)
    recipient_exists = exists().where(
        AnnouncementRecipient.announcement_id == Announcement.id,
        AnnouncementRecipient.user_id == user_id,
    )
    any_recipient_exists = exists().where(
        AnnouncementRecipient.announcement_id == Announcement.id
    )
    targeted_exists = exists().where(
        AnnouncementTarget.announcement_id == Announcement.id,
        AnnouncementTarget.target_type != AnnouncementTargetType.SCHOOL.value,
    )
    return and_(
        Announcement.status == AnnouncementStatus.PUBLISHED.value,
        or_(Announcement.expires_at.is_(None), Announcement.expires_at > now),
        or_(
            recipient_exists,
            and_(~any_recipient_exists, ~targeted_exists),
        ),
    )


async def clear_snapshot(session: AsyncSession, announcement_id: str) -> None:
    """Only used for tests / draft cleanup; never called after publication."""
    await session.execute(
        delete(AnnouncementRecipient).where(
            AnnouncementRecipient.announcement_id == announcement_id
        )
    )
