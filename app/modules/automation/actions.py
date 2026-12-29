"""Deterministic automation actions.

Actions only read aggregate counts and create in-app notifications. They never
call external providers, execute code, run arbitrary SQL, or mutate school
records. Recipients are resolved from same-school active memberships with an
approved role code.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import distinct, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import local_today
from app.core.errors import InvalidRequestError
from app.modules.attendance.enums import AttendanceStatus
from app.modules.attendance.models import AttendanceRecord, AttendanceSession
from app.modules.automation.enums import AutomationRunStatus, AutomationType
from app.modules.automation.models import Automation
from app.modules.hr.enums import LeaveApplicationStatus
from app.modules.hr.leave.models import LeaveApplication
from app.modules.iam.enums import MembershipStatus
from app.modules.iam.models import Membership, MembershipRole, Role, User
from app.modules.intelligence import repository as intelligence_repository
from app.modules.intelligence.periods import Period, school_timezone
from app.modules.notifications import service as notifications_service

RECIPIENT_LIMIT = 500


async def resolve_recipient_user_ids(
    session: AsyncSession,
    *,
    organization_id: str,
    school_id: str,
    role_codes: list[str],
) -> list[str]:
    now = datetime.now(UTC)
    today = now.date()
    stmt = (
        select(distinct(Membership.user_id))
        .join(User, User.id == Membership.user_id)
        .join(MembershipRole, MembershipRole.membership_id == Membership.id)
        .join(Role, Role.id == MembershipRole.role_id)
        .where(
            Membership.organization_id == organization_id,
            Membership.status == MembershipStatus.ACTIVE.value,
            User.status == "ACTIVE",
            User.deleted_at.is_(None),
            Role.code.in_(role_codes),
            Role.organization_id.is_(None),
            Role.deleted_at.is_(None),
            or_(
                Membership.school_id == school_id,
                Membership.school_id.is_(None),
            ),
            or_(Membership.start_date.is_(None), Membership.start_date <= today),
            or_(Membership.end_date.is_(None), Membership.end_date >= today),
            or_(MembershipRole.expires_at.is_(None), MembershipRole.expires_at > now),
        )
        .order_by(Membership.user_id)
        .limit(RECIPIENT_LIMIT)
    )
    return list((await session.scalars(stmt)).all())


async def _notify(
    session: AsyncSession,
    *,
    automation: Automation,
    occurrence_key: str,
    recipients: list[str],
    title: str,
    body: str,
) -> int:
    count = 0
    for user_id in recipients:
        dedupe_key = f"AUTOMATION:{automation.id}:{occurrence_key}:{user_id}"[:200]
        await notifications_service.create_notification(
            session,
            user_id=user_id,
            org_id=automation.organization_id,
            school_id=automation.school_id,
            type="AUTOMATION",
            title=title[:500],
            body=body,
            entity_type="automation",
            entity_id=automation.id,
            dedupe_key=dedupe_key,
        )
        count += 1
    return count


async def execute_action(
    session: AsyncSession,
    automation: Automation,
    *,
    occurrence_key: str,
    event_context: dict | None = None,
) -> tuple[str, dict, int]:
    """Run one automation action.

    Returns ``(run_status, result_summary, recipient_count)`` where run_status
    is SUCCEEDED or SKIPPED (conditions not met / no recipients).
    """
    conditions = automation.conditions or {}
    action_config = automation.action_config or {}
    roles = action_config.get("recipient_roles") or ["SCHOOL_ADMIN"]
    tz_name = await school_timezone(session, automation.school_id)
    today = local_today(tz_name)

    async def dispatch(title: str, body: str, summary: dict) -> tuple[str, dict, int]:
        recipients = await resolve_recipient_user_ids(
            session,
            organization_id=automation.organization_id,
            school_id=automation.school_id,
            role_codes=list(roles),
        )
        summary = {**summary, "recipients": len(recipients)}
        if not recipients:
            summary["reason"] = "no_recipients"
            return AutomationRunStatus.SKIPPED.value, summary, 0
        sent = await _notify(
            session,
            automation=automation,
            occurrence_key=occurrence_key,
            recipients=recipients,
            title=title,
            body=body,
        )
        return AutomationRunStatus.SUCCEEDED.value, summary, sent

    if automation.automation_type == AutomationType.ATTENDANCE_SUMMARY_NOTICE.value:
        lookback_days = int(conditions.get("lookback_days", 1))
        period = Period(
            start_date=today - timedelta(days=lookback_days - 1),
            end_date=today,
            academic_year_id=None,
            timezone=tz_name,
        )
        metrics = await intelligence_repository.attendance_summary(
            session, automation.school_id, period
        )
        countable = int(metrics["countable_records"])
        rate = float(metrics["present_rate_percent"])
        if countable == 0:
            return (
                AutomationRunStatus.SKIPPED.value,
                {"reason": "no_attendance_data", "countable_records": 0},
                0,
            )
        return await dispatch(
            "Attendance summary notice",
            (
                f"Attendance present rate is {rate:.2f}% across {countable} countable records "
                f"for {period.start_date.isoformat()} to {period.end_date.isoformat()}."
            ),
            {"attendance_present_rate_percent": rate, "countable_records": countable},
        )

    if automation.automation_type == AutomationType.PENDING_LEAVE_REMINDER.value:
        older_than_days = int(conditions.get("older_than_days", 2))
        cutoff = datetime.now(UTC) - timedelta(days=older_than_days)
        pending = int(
            await session.scalar(
                select(func.count())
                .select_from(LeaveApplication)
                .where(
                    LeaveApplication.school_id == automation.school_id,
                    LeaveApplication.deleted_at.is_(None),
                    LeaveApplication.status == LeaveApplicationStatus.PENDING.value,
                    LeaveApplication.created_at <= cutoff,
                )
            )
            or 0
        )
        if pending == 0:
            return (
                AutomationRunStatus.SKIPPED.value,
                {"reason": "no_pending_leave", "pending_leave_applications": 0},
                0,
            )
        return await dispatch(
            "Pending leave reminder",
            f"{pending} leave application(s) have been pending for more than {older_than_days} day(s).",
            {"pending_leave_applications": pending},
        )

    if automation.automation_type == AutomationType.LOW_STOCK_ALERT.value:
        minimum = int(conditions.get("min_low_stock_items", 1))
        low_stock = await intelligence_repository.low_stock_items_as_of(
            session, automation.school_id, today
        )
        if low_stock < minimum:
            return (
                AutomationRunStatus.SKIPPED.value,
                {
                    "reason": "condition_not_met",
                    "inventory_low_stock_items": low_stock,
                    "min_low_stock_items": minimum,
                },
                0,
            )
        return await dispatch(
            "Low stock alert",
            f"{low_stock} active inventory item(s) are below minimum stock.",
            {"inventory_low_stock_items": low_stock},
        )

    if automation.automation_type == AutomationType.ATTENDANCE_EXCEPTION_ALERT.value:
        payload = (event_context or {}).get("payload") or {}
        session_id = payload.get("session_id")
        if not session_id:
            return (
                AutomationRunStatus.SKIPPED.value,
                {"reason": "missing_session_reference"},
                0,
            )
        attendance_session = await session.scalar(
            select(AttendanceSession).where(
                AttendanceSession.id == str(session_id),
                AttendanceSession.school_id == automation.school_id,
            )
        )
        if attendance_session is None:
            return (
                AutomationRunStatus.SKIPPED.value,
                {"reason": "session_not_found"},
                0,
            )
        absent_count = int(
            await session.scalar(
                select(func.count())
                .select_from(AttendanceRecord)
                .where(
                    AttendanceRecord.session_id == attendance_session.id,
                    AttendanceRecord.school_id == automation.school_id,
                    AttendanceRecord.status == AttendanceStatus.ABSENT.value,
                )
            )
            or 0
        )
        threshold = int(conditions.get("absent_count_gte", 1))
        if absent_count < threshold:
            return (
                AutomationRunStatus.SKIPPED.value,
                {
                    "reason": "condition_not_met",
                    "absent_count": absent_count,
                    "absent_count_gte": threshold,
                },
                0,
            )
        return await dispatch(
            "Attendance exception alert",
            (
                f"{absent_count} student(s) were marked absent in attendance submitted "
                f"for {attendance_session.session_date.isoformat()}."
            ),
            {
                "absent_count": absent_count,
                "session_date": attendance_session.session_date.isoformat(),
            },
        )

    raise InvalidRequestError(
        f"Unsupported automation type: {automation.automation_type}",
        code="AUTOMATION_TYPE_INVALID",
    )
