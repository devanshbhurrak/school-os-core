"""Deterministic rule-based insights.

These insights use fixed thresholds and plain arithmetic. They are not AI
predictions and never name individual students or staff.
"""
from __future__ import annotations

from datetime import date, datetime

from app.modules.intelligence.enums import InsightSeverity
from app.modules.intelligence.schemas import Insight

ATTENDANCE_RATE_WARNING_THRESHOLD = 85.0
PENDING_LEAVE_WARNING_THRESHOLD = 5


def build_insights(
    metrics_by_report: dict[str, dict[str, int | float]],
    *,
    generated_at: datetime,
    period_start: date,
    period_end: date,
) -> list[Insight]:
    insights: list[Insight] = []

    def add(
        code: str,
        severity: InsightSeverity,
        title: str,
        detail: str,
        report_key: str,
        metrics: dict[str, int | float],
    ) -> None:
        insights.append(
            Insight(
                code=code,
                severity=severity.value,
                title=title,
                detail=detail,
                report_key=report_key,
                metrics=metrics,
                generated_at=generated_at,
                period_start=period_start,
                period_end=period_end,
            )
        )

    attendance = metrics_by_report.get("attendance_summary")
    if attendance is not None:
        countable = int(attendance.get("countable_records", 0))
        rate = float(attendance.get("present_rate_percent", 0.0))
        if countable == 0:
            add(
                "ATTENDANCE_NO_DATA",
                InsightSeverity.INFO,
                "No submitted attendance in period",
                "There are no submitted or amended attendance records in the selected period.",
                "attendance_summary",
                {"countable_records": countable},
            )
        elif rate < ATTENDANCE_RATE_WARNING_THRESHOLD:
            add(
                "ATTENDANCE_BELOW_THRESHOLD",
                InsightSeverity.WARNING,
                "Attendance below threshold",
                f"Present rate is {rate:.2f}%, below the {ATTENDANCE_RATE_WARNING_THRESHOLD:.0f}% threshold.",
                "attendance_summary",
                {"present_rate_percent": rate, "countable_records": countable},
            )

    hr = metrics_by_report.get("hr_summary")
    if hr is not None:
        pending = int(hr.get("leave_applications_pending", 0))
        if pending > 0:
            severity = (
                InsightSeverity.WARNING
                if pending >= PENDING_LEAVE_WARNING_THRESHOLD
                else InsightSeverity.INFO
            )
            add(
                "PENDING_LEAVE_BACKLOG",
                severity,
                "Pending leave applications",
                f"{pending} leave application(s) are waiting for review.",
                "hr_summary",
                {"leave_applications_pending": pending},
            )

    operations = metrics_by_report.get("operations_summary")
    if operations is not None:
        overdue = int(operations.get("library_loans_overdue", 0))
        if overdue > 0:
            add(
                "LIBRARY_OVERDUE_LOANS",
                InsightSeverity.WARNING,
                "Overdue library loans",
                f"{overdue} library loan(s) are overdue as of the report end date.",
                "operations_summary",
                {"library_loans_overdue": overdue},
            )
        low_stock = int(operations.get("inventory_low_stock_items", 0))
        if low_stock > 0:
            add(
                "LOW_STOCK_ITEMS",
                InsightSeverity.WARNING,
                "Inventory items below minimum stock",
                f"{low_stock} active inventory item(s) are below minimum stock as of the report end date.",
                "operations_summary",
                {"inventory_low_stock_items": low_stock},
            )

    quality = metrics_by_report.get("data_quality_summary")
    if quality is not None:
        without_enrollment = int(quality.get("active_students_without_active_enrollment", 0))
        if without_enrollment > 0:
            add(
                "STUDENTS_WITHOUT_ENROLLMENT",
                InsightSeverity.WARNING,
                "Active students without active enrollment",
                f"{without_enrollment} active student(s) have no active enrollment covering the report end date.",
                "data_quality_summary",
                {"active_students_without_active_enrollment": without_enrollment},
            )
        without_contact = int(quality.get("active_students_without_contact", 0))
        if without_contact > 0:
            add(
                "STUDENTS_WITHOUT_CONTACT",
                InsightSeverity.INFO,
                "Students without contact details",
                f"{without_contact} active student(s) have neither a primary phone nor a primary email.",
                "data_quality_summary",
                {"active_students_without_contact": without_contact},
            )
        drafts = int(quality.get("draft_attendance_sessions_in_period", 0))
        if drafts > 0:
            add(
                "DRAFT_ATTENDANCE_SESSIONS",
                InsightSeverity.INFO,
                "Draft attendance sessions",
                f"{drafts} attendance session(s) in the period are still in draft and are excluded from official attendance metrics.",
                "data_quality_summary",
                {"draft_attendance_sessions_in_period": drafts},
            )

    return insights
