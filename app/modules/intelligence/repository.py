"""School-scoped aggregate queries for intelligence reports.

Every query filters explicitly on ``school_id`` (tenant isolation is also
enforced by repository context and PostgreSQL RLS). Queries are aggregate or
bounded; they never load large row sets into application memory.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import case, distinct, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import local_day_bounds_utc
from app.modules.academic.models import Cohort
from app.modules.announcements.models import Announcement
from app.modules.attendance.enums import AttendanceSessionStatus, AttendanceStatus
from app.modules.attendance.models import AttendanceRecord, AttendanceSession
from app.modules.hr.attendance.models import StaffAttendanceRecord
from app.modules.hr.employees.models import Employee
from app.modules.hr.enums import LeaveApplicationStatus
from app.modules.hr.leave.models import LeaveApplication
from app.modules.intelligence.metrics import (
    attendance_present_rate_percent,
    percent,
    staff_present_rate_percent,
)
from app.modules.intelligence.periods import Period
from app.modules.notifications.models import Notification, NotificationDelivery
from app.modules.operations.enums import CopyStatus, EntityStatus, LoanStatus
from app.modules.operations.hostel.models import Hostel, HostelAllocation, HostelBed
from app.modules.operations.inventory.models import (
    Asset,
    InventoryItem,
    InventoryStockMovement,
)
from app.modules.operations.library.models import LibraryBook, LibraryCopy, LibraryLoan
from app.modules.operations.transport.models import (
    StudentTransportAssignment,
    TransportRoute,
    Vehicle,
)
from app.modules.people.models import Person
from app.modules.students.enums import EnrollmentStatus, StudentStatus
from app.modules.students.models import Student, StudentEnrollment


def _cohort_filter(school_id: str, cohort_id: str | None, academic_class_id: str | None):
    """Build session cohort predicates, including the optional class filter."""
    clauses = []
    if cohort_id:
        clauses.append(AttendanceSession.cohort_id == cohort_id)
    if academic_class_id:
        clauses.append(
            AttendanceSession.cohort_id.in_(
                select(Cohort.id).where(
                    Cohort.school_id == school_id,
                    Cohort.academic_class_id == academic_class_id,
                    Cohort.deleted_at.is_(None),
                )
            )
        )
    return clauses


def _enrollment_filters(
    school_id: str,
    period: Period,
    *,
    academic_year_id: str | None,
    cohort_id: str | None,
    academic_class_id: str | None,
):
    clauses = [
        StudentEnrollment.school_id == school_id,
        StudentEnrollment.start_date <= period.end_date,
        or_(
            StudentEnrollment.end_date.is_(None),
            StudentEnrollment.end_date >= period.start_date,
        ),
    ]
    year_id = academic_year_id or period.academic_year_id
    if year_id:
        clauses.append(StudentEnrollment.academic_year_id == year_id)
    if cohort_id:
        clauses.append(StudentEnrollment.cohort_id == cohort_id)
    if academic_class_id:
        clauses.append(StudentEnrollment.academic_class_id == academic_class_id)
    return clauses


async def attendance_summary(
    session: AsyncSession,
    school_id: str,
    period: Period,
    *,
    cohort_id: str | None = None,
    academic_class_id: str | None = None,
) -> dict:
    base_where = [
        AttendanceSession.school_id == school_id,
        AttendanceRecord.school_id == school_id,
        AttendanceSession.session_date >= period.start_date,
        AttendanceSession.session_date <= period.end_date,
        AttendanceSession.status.in_(
            [AttendanceSessionStatus.SUBMITTED.value, AttendanceSessionStatus.AMENDED.value]
        ),
    ]
    base_where.extend(_cohort_filter(school_id, cohort_id, academic_class_id))

    row = (
        await session.execute(
            select(
                func.count().label("total_records"),
                func.count().filter(AttendanceRecord.status == AttendanceStatus.PRESENT.value).label("present_count"),
                func.count().filter(AttendanceRecord.status == AttendanceStatus.ABSENT.value).label("absent_count"),
                func.count().filter(AttendanceRecord.status == AttendanceStatus.LATE.value).label("late_count"),
                func.count().filter(AttendanceRecord.status == AttendanceStatus.EXCUSED.value).label("excused_count"),
                func.count().filter(AttendanceRecord.status == AttendanceStatus.HOLIDAY.value).label("holiday_count"),
            )
            .select_from(AttendanceRecord)
            .join(AttendanceSession, AttendanceRecord.session_id == AttendanceSession.id)
            .where(*base_where)
        )
    ).one()

    counts = {
        "total_records": int(row.total_records or 0),
        "present_count": int(row.present_count or 0),
        "absent_count": int(row.absent_count or 0),
        "late_count": int(row.late_count or 0),
        "excused_count": int(row.excused_count or 0),
        "holiday_count": int(row.holiday_count or 0),
    }
    countable = counts["total_records"] - counts["holiday_count"]
    counts["countable_records"] = countable
    counts["present_rate_percent"] = attendance_present_rate_percent(counts)
    counts["absence_rate_percent"] = percent(counts["absent_count"], countable)
    return counts


async def attendance_sessions_submitted(
    session: AsyncSession,
    school_id: str,
    period: Period,
    *,
    cohort_id: str | None = None,
    academic_class_id: str | None = None,
) -> int:
    clauses = [
        AttendanceSession.school_id == school_id,
        AttendanceSession.session_date >= period.start_date,
        AttendanceSession.session_date <= period.end_date,
        AttendanceSession.status.in_(
            [AttendanceSessionStatus.SUBMITTED.value, AttendanceSessionStatus.AMENDED.value]
        ),
    ]
    clauses.extend(_cohort_filter(school_id, cohort_id, academic_class_id))
    count = await session.scalar(select(func.count()).select_from(AttendanceSession).where(*clauses))
    return int(count or 0)


async def attendance_trend(
    session: AsyncSession,
    school_id: str,
    period: Period,
    *,
    cohort_id: str | None = None,
    academic_class_id: str | None = None,
) -> tuple[dict, list[dict]]:
    where = [
        AttendanceSession.school_id == school_id,
        AttendanceRecord.school_id == school_id,
        AttendanceSession.session_date >= period.start_date,
        AttendanceSession.session_date <= period.end_date,
        AttendanceSession.status.in_(
            [AttendanceSessionStatus.SUBMITTED.value, AttendanceSessionStatus.AMENDED.value]
        ),
    ]
    where.extend(_cohort_filter(school_id, cohort_id, academic_class_id))
    rows = (
        await session.execute(
            select(
                AttendanceSession.session_date,
                func.count().label("total_records"),
                func.count().filter(AttendanceRecord.status == AttendanceStatus.PRESENT.value).label("present_count"),
                func.count().filter(AttendanceRecord.status == AttendanceStatus.ABSENT.value).label("absent_count"),
                func.count().filter(AttendanceRecord.status == AttendanceStatus.LATE.value).label("late_count"),
                func.count().filter(AttendanceRecord.status == AttendanceStatus.EXCUSED.value).label("excused_count"),
                func.count().filter(AttendanceRecord.status == AttendanceStatus.HOLIDAY.value).label("holiday_count"),
            )
            .select_from(AttendanceRecord)
            .join(AttendanceSession, AttendanceRecord.session_id == AttendanceSession.id)
            .where(*where)
            .group_by(AttendanceSession.session_date)
            .order_by(AttendanceSession.session_date)
        )
    ).all()

    breakdown: list[dict] = []
    totals = {"present_count": 0, "absent_count": 0, "late_count": 0, "excused_count": 0, "holiday_count": 0, "total_records": 0}
    for row in rows:
        counts = {
            "present_count": int(row.present_count or 0),
            "absent_count": int(row.absent_count or 0),
            "late_count": int(row.late_count or 0),
            "excused_count": int(row.excused_count or 0),
            "holiday_count": int(row.holiday_count or 0),
            "total_records": int(row.total_records or 0),
        }
        for key, value in counts.items():
            totals[key] += value
        breakdown.append(
            {
                "date": row.session_date.isoformat(),
                **counts,
                "present_rate_percent": attendance_present_rate_percent(counts),
            }
        )
    metrics = {
        "days_with_records": len(rows),
        "total_records": totals["total_records"],
        "present_rate_percent": attendance_present_rate_percent(totals),
    }
    return metrics, breakdown


async def enrollment_summary(
    session: AsyncSession,
    school_id: str,
    period: Period,
    *,
    academic_year_id: str | None = None,
    cohort_id: str | None = None,
    academic_class_id: str | None = None,
) -> dict:
    active_students = int(
        await session.scalar(
            select(func.count())
            .select_from(Student)
            .where(
                Student.school_id == school_id,
                Student.deleted_at.is_(None),
                Student.status == StudentStatus.ACTIVE.value,
            )
        )
        or 0
    )
    filters = _enrollment_filters(
        school_id,
        period,
        academic_year_id=academic_year_id,
        cohort_id=cohort_id,
        academic_class_id=academic_class_id,
    )
    active_row = (
        await session.execute(
            select(
                func.count().label("enrollments"),
                func.count(distinct(StudentEnrollment.student_id)).label("students"),
            )
            .where(
                *filters,
                StudentEnrollment.status == EnrollmentStatus.ACTIVE.value,
            )
        )
    ).one()
    new_enrollments = int(
        await session.scalar(
            select(func.count())
            .select_from(StudentEnrollment)
            .where(
                *filters,
                StudentEnrollment.start_date >= period.start_date,
                StudentEnrollment.start_date <= period.end_date,
            )
        )
        or 0
    )
    exited = int(
        await session.scalar(
            select(func.count())
            .select_from(StudentEnrollment)
            .where(
                *filters,
                StudentEnrollment.status.in_(
                    [EnrollmentStatus.WITHDRAWN.value, EnrollmentStatus.TRANSFERRED.value]
                ),
                StudentEnrollment.end_date.is_not(None),
                StudentEnrollment.end_date >= period.start_date,
                StudentEnrollment.end_date <= period.end_date,
            )
        )
        or 0
    )
    return {
        "active_students": active_students,
        "enrollments_active_in_period": int(active_row.enrollments or 0),
        "enrolled_students": int(active_row.students or 0),
        "new_enrollments_in_period": new_enrollments,
        "exited_enrollments_in_period": exited,
    }


async def hr_summary(session: AsyncSession, school_id: str, period: Period) -> tuple[dict, dict[str, list[dict]]]:
    employees_active = int(
        await session.scalar(
            select(func.count())
            .select_from(Employee)
            .where(
                Employee.school_id == school_id,
                Employee.deleted_at.is_(None),
                Employee.status == EntityStatus.ACTIVE.value,
            )
        )
        or 0
    )
    staff_rows = (
        await session.execute(
            select(StaffAttendanceRecord.status, func.count())
            .where(
                StaffAttendanceRecord.school_id == school_id,
                StaffAttendanceRecord.attendance_date >= period.start_date,
                StaffAttendanceRecord.attendance_date <= period.end_date,
            )
            .group_by(StaffAttendanceRecord.status)
        )
    ).all()
    staff_by_status = {str(status): int(count) for status, count in staff_rows}

    leave_rows = (
        await session.execute(
            select(LeaveApplication.status, func.count())
            .where(
                LeaveApplication.school_id == school_id,
                LeaveApplication.deleted_at.is_(None),
                LeaveApplication.start_date <= period.end_date,
                LeaveApplication.end_date >= period.start_date,
            )
            .group_by(LeaveApplication.status)
        )
    ).all()
    leave_by_status = {str(status): int(count) for status, count in leave_rows}

    metrics = {
        "employees_active": employees_active,
        "staff_attendance_records": sum(staff_by_status.values()),
        "staff_present_count": staff_by_status.get("PRESENT", 0),
        "staff_absent_count": staff_by_status.get("ABSENT", 0),
        "staff_on_leave_count": staff_by_status.get("ON_LEAVE", 0),
        "staff_present_rate_percent": staff_present_rate_percent(staff_by_status),
        "leave_applications_total": sum(leave_by_status.values()),
        "leave_applications_pending": leave_by_status.get(LeaveApplicationStatus.PENDING.value, 0),
    }
    breakdowns = {
        "staff_attendance_by_status": [
            {"status": status, "count": count} for status, count in sorted(staff_by_status.items())
        ],
        "leave_applications_by_status": [
            {"status": status, "count": count} for status, count in sorted(leave_by_status.items())
        ],
    }
    return metrics, breakdowns


async def communication_summary(session: AsyncSession, school_id: str, period: Period) -> tuple[dict, dict[str, list[dict]]]:
    start_utc, end_utc = local_day_bounds_utc(period.start_date, period.end_date, period.timezone)
    announcements_published = int(
        await session.scalar(
            select(func.count())
            .select_from(Announcement)
            .where(
                Announcement.school_id == school_id,
                Announcement.deleted_at.is_(None),
                Announcement.published_at.is_not(None),
                Announcement.published_at >= start_utc,
                Announcement.published_at < end_utc,
            )
        )
        or 0
    )
    announcements_created = int(
        await session.scalar(
            select(func.count())
            .select_from(Announcement)
            .where(
                Announcement.school_id == school_id,
                Announcement.deleted_at.is_(None),
                Announcement.created_at >= start_utc,
                Announcement.created_at < end_utc,
            )
        )
        or 0
    )
    notifications_total = int(
        await session.scalar(
            select(func.count())
            .select_from(Notification)
            .where(
                Notification.school_id == school_id,
                Notification.created_at >= start_utc,
                Notification.created_at < end_utc,
            )
        )
        or 0
    )
    delivery_status_rows = (
        await session.execute(
            select(NotificationDelivery.status, func.count())
            .where(
                NotificationDelivery.school_id == school_id,
                NotificationDelivery.created_at >= start_utc,
                NotificationDelivery.created_at < end_utc,
            )
            .group_by(NotificationDelivery.status)
        )
    ).all()
    delivery_by_status = {str(status): int(count) for status, count in delivery_status_rows}
    delivery_channel_rows = (
        await session.execute(
            select(NotificationDelivery.channel, NotificationDelivery.status, func.count())
            .where(
                NotificationDelivery.school_id == school_id,
                NotificationDelivery.created_at >= start_utc,
                NotificationDelivery.created_at < end_utc,
            )
            .group_by(NotificationDelivery.channel, NotificationDelivery.status)
        )
    ).all()
    metrics = {
        "announcements_published": announcements_published,
        "announcements_created": announcements_created,
        "notifications_total": notifications_total,
        "deliveries_total": sum(delivery_by_status.values()),
        "deliveries_sent": delivery_by_status.get("SENT", 0),
        "deliveries_failed": delivery_by_status.get("FAILED", 0)
        + delivery_by_status.get("DEAD_LETTERED", 0),
    }
    breakdowns = {
        "deliveries_by_status": [
            {"status": status, "count": count} for status, count in sorted(delivery_by_status.items())
        ],
        "deliveries_by_channel": [
            {"channel": str(channel), "status": str(status), "count": int(count)}
            for channel, status, count in delivery_channel_rows
        ],
    }
    return metrics, breakdowns


async def low_stock_items_as_of(session: AsyncSession, school_id: str, as_of: date) -> int:
    net_stock = func.coalesce(
        func.sum(
            case(
                (InventoryStockMovement.direction == "IN", InventoryStockMovement.quantity),
                else_=-InventoryStockMovement.quantity,
            )
        ),
        0,
    )
    balances = (
        select(
            InventoryStockMovement.item_id.label("item_id"),
            net_stock.label("net_stock"),
        )
        .where(
            InventoryStockMovement.school_id == school_id,
            InventoryStockMovement.occurred_on <= as_of,
        )
        .group_by(InventoryStockMovement.item_id)
        .subquery()
    )
    count = await session.scalar(
        select(func.count())
        .select_from(InventoryItem)
        .outerjoin(balances, balances.c.item_id == InventoryItem.id)
        .where(
            InventoryItem.school_id == school_id,
            InventoryItem.deleted_at.is_(None),
            InventoryItem.status == EntityStatus.ACTIVE.value,
            InventoryItem.minimum_stock > 0,
            func.coalesce(balances.c.net_stock, 0) < InventoryItem.minimum_stock,
        )
    )
    return int(count or 0)


async def overdue_library_loans_as_of(session: AsyncSession, school_id: str, as_of: date) -> int:
    return int(
        await session.scalar(
            select(func.count())
            .select_from(LibraryLoan)
            .where(
                LibraryLoan.school_id == school_id,
                LibraryLoan.status == LoanStatus.ACTIVE.value,
                LibraryLoan.due_on < as_of,
            )
        )
        or 0
    )


async def operations_summary(session: AsyncSession, school_id: str, period: Period) -> dict:
    as_of = period.end_date

    async def scalar_count(stmt) -> int:
        return int(await session.scalar(stmt) or 0)

    routes_active = await scalar_count(
        select(func.count())
        .select_from(TransportRoute)
        .where(
            TransportRoute.school_id == school_id,
            TransportRoute.deleted_at.is_(None),
            TransportRoute.status == EntityStatus.ACTIVE.value,
        )
    )
    vehicles_active = await scalar_count(
        select(func.count())
        .select_from(Vehicle)
        .where(
            Vehicle.school_id == school_id,
            Vehicle.deleted_at.is_(None),
            Vehicle.status == "ACTIVE",
        )
    )
    student_transport_active = await scalar_count(
        select(func.count())
        .select_from(StudentTransportAssignment)
        .where(
            StudentTransportAssignment.school_id == school_id,
            StudentTransportAssignment.status == "ACTIVE",
            StudentTransportAssignment.effective_from <= as_of,
            or_(
                StudentTransportAssignment.effective_to.is_(None),
                StudentTransportAssignment.effective_to >= as_of,
            ),
        )
    )
    library_books_total = await scalar_count(
        select(func.count())
        .select_from(LibraryBook)
        .where(LibraryBook.school_id == school_id, LibraryBook.deleted_at.is_(None))
    )
    library_copies_available = await scalar_count(
        select(func.count())
        .select_from(LibraryCopy)
        .where(
            LibraryCopy.school_id == school_id,
            LibraryCopy.deleted_at.is_(None),
            LibraryCopy.status == CopyStatus.AVAILABLE.value,
        )
    )
    library_loans_active = await scalar_count(
        select(func.count())
        .select_from(LibraryLoan)
        .where(
            LibraryLoan.school_id == school_id,
            LibraryLoan.status == LoanStatus.ACTIVE.value,
        )
    )
    library_loans_overdue = await overdue_library_loans_as_of(session, school_id, as_of)
    inventory_items_active = await scalar_count(
        select(func.count())
        .select_from(InventoryItem)
        .where(
            InventoryItem.school_id == school_id,
            InventoryItem.deleted_at.is_(None),
            InventoryItem.status == EntityStatus.ACTIVE.value,
        )
    )
    low_stock = await low_stock_items_as_of(session, school_id, as_of)
    assets_active = await scalar_count(
        select(func.count())
        .select_from(Asset)
        .where(
            Asset.school_id == school_id,
            Asset.deleted_at.is_(None),
            Asset.status == "ACTIVE",
        )
    )
    hostels_active = await scalar_count(
        select(func.count())
        .select_from(Hostel)
        .where(
            Hostel.school_id == school_id,
            Hostel.deleted_at.is_(None),
            Hostel.status == EntityStatus.ACTIVE.value,
        )
    )
    beds_active = await scalar_count(
        select(func.count())
        .select_from(HostelBed)
        .where(
            HostelBed.school_id == school_id,
            HostelBed.deleted_at.is_(None),
            HostelBed.status == "ACTIVE",
        )
    )
    beds_occupied = await scalar_count(
        select(func.count())
        .select_from(HostelAllocation)
        .where(
            HostelAllocation.school_id == school_id,
            HostelAllocation.status == "ACTIVE",
            HostelAllocation.allocated_from <= as_of,
            or_(
                HostelAllocation.allocated_to.is_(None),
                HostelAllocation.allocated_to >= as_of,
            ),
        )
    )
    return {
        "transport_routes_active": routes_active,
        "transport_vehicles_active": vehicles_active,
        "transport_student_assignments_active": student_transport_active,
        "library_books_total": library_books_total,
        "library_copies_available": library_copies_available,
        "library_loans_active": library_loans_active,
        "library_loans_overdue": library_loans_overdue,
        "inventory_items_active": inventory_items_active,
        "inventory_low_stock_items": low_stock,
        "assets_active": assets_active,
        "hostels_active": hostels_active,
        "hostel_beds_active": beds_active,
        "hostel_beds_occupied": beds_occupied,
        "hostel_bed_occupancy_percent": percent(beds_occupied, beds_active),
    }


async def data_quality_summary(
    session: AsyncSession,
    school_id: str,
    organization_id: str,
    period: Period,
) -> dict:
    as_of = period.end_date
    active_students = int(
        await session.scalar(
            select(func.count())
            .select_from(Student)
            .where(
                Student.school_id == school_id,
                Student.deleted_at.is_(None),
                Student.status == StudentStatus.ACTIVE.value,
            )
        )
        or 0
    )
    active_enrollment_students = select(StudentEnrollment.student_id).where(
        StudentEnrollment.school_id == school_id,
        StudentEnrollment.status == EnrollmentStatus.ACTIVE.value,
        StudentEnrollment.start_date <= as_of,
        or_(
            StudentEnrollment.end_date.is_(None),
            StudentEnrollment.end_date >= as_of,
        ),
    )
    without_enrollment = int(
        await session.scalar(
            select(func.count())
            .select_from(Student)
            .where(
                Student.school_id == school_id,
                Student.deleted_at.is_(None),
                Student.status == StudentStatus.ACTIVE.value,
                Student.id.not_in(active_enrollment_students),
            )
        )
        or 0
    )
    without_contact = int(
        await session.scalar(
            select(func.count())
            .select_from(Student)
            .join(Person, Person.id == Student.person_id)
            .where(
                Student.school_id == school_id,
                Student.deleted_at.is_(None),
                Student.status == StudentStatus.ACTIVE.value,
                Person.organization_id == organization_id,
                Person.deleted_at.is_(None),
                Person.primary_phone.is_(None),
                Person.primary_email.is_(None),
            )
        )
        or 0
    )
    draft_sessions = int(
        await session.scalar(
            select(func.count())
            .select_from(AttendanceSession)
            .where(
                AttendanceSession.school_id == school_id,
                AttendanceSession.status == AttendanceSessionStatus.DRAFT.value,
                AttendanceSession.session_date >= period.start_date,
                AttendanceSession.session_date <= period.end_date,
            )
        )
        or 0
    )
    pending_leave = int(
        await session.scalar(
            select(func.count())
            .select_from(LeaveApplication)
            .where(
                LeaveApplication.school_id == school_id,
                LeaveApplication.deleted_at.is_(None),
                LeaveApplication.status == LeaveApplicationStatus.PENDING.value,
            )
        )
        or 0
    )
    overdue_loans = await overdue_library_loans_as_of(session, school_id, as_of)
    return {
        "active_students": active_students,
        "active_students_without_active_enrollment": without_enrollment,
        "active_students_without_contact": without_contact,
        "draft_attendance_sessions_in_period": draft_sessions,
        "pending_leave_applications": pending_leave,
        "overdue_library_loans": overdue_loans,
    }
