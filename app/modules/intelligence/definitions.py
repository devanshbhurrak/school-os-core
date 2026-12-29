"""Code-defined report catalogue and explicit metric definitions.

No user-defined SQL or arbitrary table selection exists. Every report exposes
only these approved metrics and dimensions.
"""
from __future__ import annotations

from app.modules.intelligence.enums import ReportCategory
from app.modules.intelligence.permissions import P_REPORT_READ
from app.modules.intelligence.schemas import MetricDefinition, ReportDefinition

COMMON_FILTERS = [
    "start_date",
    "end_date",
    "academic_year_id",
    "cohort_id",
    "academic_class_id",
]
COMMON_NOTES = [
    "All metrics are calculated deterministically from school-scoped records.",
    "Date boundaries use the school's configured timezone.",
]


def _metric(
    key: str,
    label: str,
    unit: str,
    formula: str,
    description: str | None = None,
) -> MetricDefinition:
    return MetricDefinition(
        key=key, label=label, unit=unit, formula=formula, description=description
    )


REPORT_DEFINITIONS: dict[str, ReportDefinition] = {
    "school_overview": ReportDefinition(
        key="school_overview",
        title="School overview",
        description="Operational snapshot of students, attendance, staff, communication and operations.",
        category=ReportCategory.OPERATIONAL.value,
        required_permission=P_REPORT_READ.code,
        supported_filters=COMMON_FILTERS,
        data_sources=[
            "students",
            "student_enrollments",
            "attendance_sessions",
            "attendance_records",
            "employees",
            "announcements",
            "library_loans",
            "inventory_items",
            "inventory_stock_movements",
            "hostel_beds",
            "hostel_allocations",
        ],
        metrics=[
            _metric("active_students", "Active students", "COUNT", "Count of students with status ACTIVE and not deleted (current snapshot)."),
            _metric("active_enrollments", "Active enrollments in period", "COUNT", "Count of enrollments with status ACTIVE overlapping the report period."),
            _metric("attendance_sessions_submitted", "Submitted attendance sessions", "COUNT", "Count of attendance sessions with status SUBMITTED or AMENDED and session_date in the period."),
            _metric("attendance_present_rate_percent", "Attendance present rate", "PERCENT", "PRESENT / (PRESENT + ABSENT + LATE + EXCUSED) * 100 using submitted/amended sessions in the period."),
            _metric("employees_active", "Active employees", "COUNT", "Count of employees with status ACTIVE and not deleted (current snapshot)."),
            _metric("announcements_published", "Announcements published", "COUNT", "Count of announcements with published_at inside the school-local report period."),
            _metric("library_overdue_loans", "Overdue library loans", "COUNT", "Count of ACTIVE loans whose due_on is before the report end date."),
            _metric("low_stock_items", "Low stock items", "COUNT", "Count of ACTIVE items whose net stock as of the report end date is below minimum_stock."),
            _metric("hostel_bed_occupancy_percent", "Hostel bed occupancy", "PERCENT", "Occupied active beds as of the report end date / active beds * 100."),
        ],
        notes=COMMON_NOTES + ["Student and employee snapshot counts describe the current state at generation time."],
    ),
    "attendance_summary": ReportDefinition(
        key="attendance_summary",
        title="Attendance summary",
        description="Aggregated student attendance over a bounded date range.",
        category=ReportCategory.ATTENDANCE.value,
        required_permission=P_REPORT_READ.code,
        supported_filters=COMMON_FILTERS,
        data_sources=["attendance_sessions", "attendance_records"],
        metrics=[
            _metric("total_records", "Total attendance records", "COUNT", "Count of attendance records in SUBMITTED or AMENDED sessions in the period."),
            _metric("present_count", "Present", "COUNT", "Records with status PRESENT."),
            _metric("absent_count", "Absent", "COUNT", "Records with status ABSENT."),
            _metric("late_count", "Late", "COUNT", "Records with status LATE."),
            _metric("excused_count", "Excused", "COUNT", "Records with status EXCUSED."),
            _metric("holiday_count", "Holiday", "COUNT", "Records with status HOLIDAY."),
            _metric("countable_records", "Countable records", "COUNT", "total_records minus holiday_count."),
            _metric("present_rate_percent", "Present rate", "PERCENT", "present_count / (present_count + absent_count + late_count + excused_count) * 100."),
            _metric("absence_rate_percent", "Absence rate", "PERCENT", "absent_count / (present_count + absent_count + late_count + excused_count) * 100."),
        ],
        notes=COMMON_NOTES + ["Draft attendance sessions are excluded from all official attendance metrics."],
    ),
    "attendance_trend": ReportDefinition(
        key="attendance_trend",
        title="Attendance trend",
        description="Daily attendance counts and present rate within the report period.",
        category=ReportCategory.ATTENDANCE.value,
        required_permission=P_REPORT_READ.code,
        supported_filters=COMMON_FILTERS,
        data_sources=["attendance_sessions", "attendance_records"],
        metrics=[
            _metric("days_with_records", "Days with attendance", "COUNT", "Count of distinct session dates with submitted/amended attendance in the period."),
            _metric("total_records", "Total attendance records", "COUNT", "Sum of attendance records across the trend rows."),
            _metric("present_rate_percent", "Present rate", "PERCENT", "present_count / countable_records * 100 across the whole period."),
        ],
        notes=COMMON_NOTES + ["Trend rows are grouped by session_date and bounded to the validated report range."],
    ),
    "enrollment_summary": ReportDefinition(
        key="enrollment_summary",
        title="Enrollment summary",
        description="Enrollment counts with optional academic-year and section filters; active_students remains a school-wide current snapshot.",
        category=ReportCategory.ENROLLMENT.value,
        required_permission=P_REPORT_READ.code,
        supported_filters=COMMON_FILTERS,
        data_sources=["students", "student_enrollments"],
        metrics=[
            _metric("active_students", "Active students", "COUNT", "Count of students with status ACTIVE and not deleted (current snapshot)."),
            _metric("enrollments_active_in_period", "Active enrollments in period", "COUNT", "Count of enrollments with status ACTIVE that overlap the report period."),
            _metric("enrolled_students", "Enrolled students in period", "COUNT", "Distinct student_id values among active enrollments overlapping the period."),
            _metric("new_enrollments_in_period", "New enrollments", "COUNT", "Count of enrollments whose start_date is inside the report period."),
            _metric("exited_enrollments_in_period", "Exited enrollments", "COUNT", "Count of enrollments with status WITHDRAWN or TRANSFERRED whose end_date is inside the report period."),
        ],
        notes=COMMON_NOTES + [
            "Distinct student counting prevents duplicate counting when a student has more than one active enrollment row.",
            "active_students is a school-wide current snapshot and is not narrowed by academic-year, section or class filters.",
        ],
    ),
    "hr_summary": ReportDefinition(
        key="hr_summary",
        title="HR summary",
        description="Aggregate staff attendance and leave counts for the period.",
        category=ReportCategory.HR.value,
        required_permission=P_REPORT_READ.code,
        supported_filters=COMMON_FILTERS,
        data_sources=["employees", "staff_attendance_records", "leave_applications"],
        metrics=[
            _metric("employees_active", "Active employees", "COUNT", "Count of employees with status ACTIVE and not deleted (current snapshot)."),
            _metric("staff_attendance_records", "Staff attendance records", "COUNT", "Count of staff attendance records with attendance_date inside the period."),
            _metric("staff_present_count", "Staff present", "COUNT", "Staff attendance records with status PRESENT in the period."),
            _metric("staff_absent_count", "Staff absent", "COUNT", "Staff attendance records with status ABSENT in the period."),
            _metric("staff_on_leave_count", "Staff on leave", "COUNT", "Staff attendance records with status ON_LEAVE in the period."),
            _metric("staff_present_rate_percent", "Staff present rate", "PERCENT", "PRESENT / (PRESENT + ABSENT + LATE + HALF_DAY + EXCUSED) * 100; ON_LEAVE is excluded."),
            _metric("leave_applications_total", "Leave applications overlapping period", "COUNT", "Count of non-deleted leave applications whose start_date..end_date overlaps the period."),
            _metric("leave_applications_pending", "Pending leave applications", "COUNT", "Leave applications overlapping the period with status PENDING."),
        ],
        notes=COMMON_NOTES,
    ),
    "communication_summary": ReportDefinition(
        key="communication_summary",
        title="Communication summary",
        description="Announcement and notification delivery counts for the period.",
        category=ReportCategory.COMMUNICATION.value,
        required_permission=P_REPORT_READ.code,
        supported_filters=COMMON_FILTERS,
        data_sources=["announcements", "notifications", "notification_deliveries"],
        metrics=[
            _metric("announcements_published", "Announcements published", "COUNT", "Non-deleted announcements with published_at inside the school-local period."),
            _metric("announcements_created", "Announcements created", "COUNT", "Non-deleted announcements with created_at inside the school-local period."),
            _metric("notifications_total", "Notifications created", "COUNT", "School-scoped notifications created inside the period."),
            _metric("deliveries_total", "Delivery rows created", "COUNT", "School-scoped delivery rows created inside the period."),
            _metric("deliveries_sent", "Deliveries sent", "COUNT", "Delivery rows in the period with status SENT."),
            _metric("deliveries_failed", "Deliveries failed or dead-lettered", "COUNT", "Delivery rows in the period with status FAILED or DEAD_LETTERED."),
        ],
        notes=COMMON_NOTES + ["Delivery counts describe queued delivery rows; external delivery provider success is tracked per attempt."],
    ),
    "operations_summary": ReportDefinition(
        key="operations_summary",
        title="Operations summary",
        description="Aggregate transport, library, inventory, assets and hostel indicators.",
        category=ReportCategory.OPERATIONS.value,
        required_permission=P_REPORT_READ.code,
        supported_filters=COMMON_FILTERS,
        data_sources=[
            "transport_routes",
            "vehicles",
            "student_transport_assignments",
            "library_books",
            "library_copies",
            "library_loans",
            "inventory_items",
            "inventory_stock_movements",
            "assets",
            "hostels",
            "hostel_beds",
            "hostel_allocations",
        ],
        metrics=[
            _metric("transport_routes_active", "Active transport routes", "COUNT", "Routes with status ACTIVE and not deleted."),
            _metric("transport_vehicles_active", "Active vehicles", "COUNT", "Vehicles with status ACTIVE and not deleted."),
            _metric("transport_student_assignments_active", "Active student transport assignments", "COUNT", "Assignments with status ACTIVE covering the report end date."),
            _metric("library_books_total", "Library books", "COUNT", "Non-deleted library book catalogue records."),
            _metric("library_copies_available", "Available library copies", "COUNT", "Non-deleted copies with status AVAILABLE."),
            _metric("library_loans_active", "Active library loans", "COUNT", "Loans with status ACTIVE."),
            _metric("library_loans_overdue", "Overdue library loans", "COUNT", "ACTIVE loans with due_on before the report end date."),
            _metric("inventory_items_active", "Active inventory items", "COUNT", "Items with status ACTIVE and not deleted."),
            _metric("inventory_low_stock_items", "Low stock items", "COUNT", "ACTIVE items whose net stock as of the report end date is below minimum_stock."),
            _metric("assets_active", "Active assets", "COUNT", "Assets with status ACTIVE and not deleted."),
            _metric("hostels_active", "Active hostels", "COUNT", "Hostels with status ACTIVE and not deleted."),
            _metric("hostel_beds_active", "Active hostel beds", "COUNT", "Beds with status ACTIVE and not deleted."),
            _metric("hostel_beds_occupied", "Occupied hostel beds", "COUNT", "ACTIVE allocations covering the report end date."),
            _metric("hostel_bed_occupancy_percent", "Hostel bed occupancy", "PERCENT", "hostel_beds_occupied / hostel_beds_active * 100."),
        ],
        notes=COMMON_NOTES + ["Overdue and occupancy indicators are evaluated as of the report end date."],
    ),
    "data_quality_summary": ReportDefinition(
        key="data_quality_summary",
        title="Data quality summary",
        description="Deterministic data completeness and follow-up indicators.",
        category=ReportCategory.DATA_QUALITY.value,
        required_permission=P_REPORT_READ.code,
        supported_filters=COMMON_FILTERS,
        data_sources=[
            "students",
            "persons",
            "student_enrollments",
            "attendance_sessions",
            "leave_applications",
            "library_loans",
        ],
        metrics=[
            _metric("active_students", "Active students", "COUNT", "Count of students with status ACTIVE and not deleted."),
            _metric("active_students_without_active_enrollment", "Students without active enrollment", "COUNT", "ACTIVE students with no ACTIVE enrollment covering the report end date."),
            _metric("active_students_without_contact", "Students without contact details", "COUNT", "ACTIVE students whose person record has neither primary_phone nor primary_email."),
            _metric("draft_attendance_sessions_in_period", "Draft attendance sessions", "COUNT", "Attendance sessions with status DRAFT and session_date inside the period."),
            _metric("pending_leave_applications", "Pending leave applications", "COUNT", "Non-deleted leave applications with status PENDING."),
            _metric("overdue_library_loans", "Overdue library loans", "COUNT", "ACTIVE loans with due_on before the report end date."),
        ],
        notes=COMMON_NOTES + ["These are rule-based data checks, not AI-generated predictions."],
    ),
}


def get_definition(report_key: str) -> ReportDefinition | None:
    return REPORT_DEFINITIONS.get(report_key)


def list_definitions() -> list[ReportDefinition]:
    return list(REPORT_DEFINITIONS.values())
