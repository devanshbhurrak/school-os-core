"""Intelligence reporting service — deterministic report execution and export."""
from __future__ import annotations

import csv
import io
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext
from app.core.errors import ForbiddenError, InvalidRequestError
from app.modules.intelligence import repository
from app.modules.intelligence.common import require_school
from app.modules.intelligence.definitions import get_definition, list_definitions
from app.modules.intelligence.insights import build_insights
from app.modules.intelligence.periods import Period, resolve_period
from app.modules.intelligence.permissions import (
    P_DASHBOARD_READ,
    P_INSIGHT_LIST,
    P_REPORT_EXPORT,
    P_REPORT_READ,
)
from app.modules.intelligence.schemas import (
    Insight,
    OverviewResponse,
    ReportDefinition,
    ReportQuery,
    ReportResult,
)

SNAPSHOT_REPORT_KEYS = {"school_overview", "enrollment_summary", "hr_summary", "data_quality_summary"}


def _require_permission(ctx: RequestContext, code: str) -> None:
    if ctx.effective_scope_for(code) is None:
        raise ForbiddenError(f"Missing permission: {code}")


async def _compute_report(
    session: AsyncSession,
    ctx: RequestContext,
    definition: ReportDefinition,
    period: Period,
    query: ReportQuery,
) -> ReportResult:
    school_id = require_school(ctx)
    key = definition.key
    organization_id = ctx.organization_id or ""

    metrics: dict[str, int | float]
    breakdowns: dict[str, list[dict[str, Any]]] = {}
    record_counts: dict[str, int] = {}

    if key == "attendance_summary":
        metrics = await repository.attendance_summary(
            session,
            school_id,
            period,
            cohort_id=query.cohort_id,
            academic_class_id=query.academic_class_id,
        )
        record_counts["attendance_records"] = int(metrics["total_records"])
        breakdowns["by_status"] = [
            {"status": "PRESENT", "count": int(metrics["present_count"])},
            {"status": "ABSENT", "count": int(metrics["absent_count"])},
            {"status": "LATE", "count": int(metrics["late_count"])},
            {"status": "EXCUSED", "count": int(metrics["excused_count"])},
            {"status": "HOLIDAY", "count": int(metrics["holiday_count"])},
        ]
    elif key == "attendance_trend":
        metrics, breakdowns["daily"] = await repository.attendance_trend(
            session,
            school_id,
            period,
            cohort_id=query.cohort_id,
            academic_class_id=query.academic_class_id,
        )
        record_counts["attendance_records"] = int(metrics["total_records"])
        record_counts["daily_rows"] = len(breakdowns["daily"])
    elif key == "enrollment_summary":
        metrics = await repository.enrollment_summary(
            session,
            school_id,
            period,
            academic_year_id=query.academic_year_id,
            cohort_id=query.cohort_id,
            academic_class_id=query.academic_class_id,
        )
        record_counts["active_enrollments"] = int(metrics["enrollments_active_in_period"])
    elif key == "hr_summary":
        metrics, breakdowns = await repository.hr_summary(session, school_id, period)
        record_counts["staff_attendance_records"] = int(metrics["staff_attendance_records"])
        record_counts["leave_applications"] = int(metrics["leave_applications_total"])
    elif key == "communication_summary":
        metrics, breakdowns = await repository.communication_summary(session, school_id, period)
        record_counts["notifications"] = int(metrics["notifications_total"])
        record_counts["deliveries"] = int(metrics["deliveries_total"])
    elif key == "operations_summary":
        metrics = await repository.operations_summary(session, school_id, period)
    elif key == "data_quality_summary":
        metrics = await repository.data_quality_summary(
            session, school_id, organization_id, period
        )
        record_counts["active_students"] = int(metrics["active_students"])
    elif key == "school_overview":
        enrollment = await repository.enrollment_summary(
            session,
            school_id,
            period,
            academic_year_id=query.academic_year_id,
            cohort_id=query.cohort_id,
            academic_class_id=query.academic_class_id,
        )
        attendance = await repository.attendance_summary(
            session,
            school_id,
            period,
            cohort_id=query.cohort_id,
            academic_class_id=query.academic_class_id,
        )
        sessions_submitted = await repository.attendance_sessions_submitted(
            session,
            school_id,
            period,
            cohort_id=query.cohort_id,
            academic_class_id=query.academic_class_id,
        )
        hr_metrics, _ = await repository.hr_summary(session, school_id, period)
        comm_metrics, _ = await repository.communication_summary(session, school_id, period)
        ops_metrics = await repository.operations_summary(session, school_id, period)
        metrics = {
            "active_students": enrollment["active_students"],
            "active_enrollments": enrollment["enrollments_active_in_period"],
            "attendance_sessions_submitted": sessions_submitted,
            "attendance_present_rate_percent": attendance["present_rate_percent"],
            "employees_active": hr_metrics["employees_active"],
            "announcements_published": comm_metrics["announcements_published"],
            "library_overdue_loans": ops_metrics["library_loans_overdue"],
            "low_stock_items": ops_metrics["inventory_low_stock_items"],
            "hostel_bed_occupancy_percent": ops_metrics["hostel_bed_occupancy_percent"],
        }
        record_counts["attendance_records"] = int(attendance["total_records"])
    else:  # pragma: no cover - definitions and dispatch are kept in sync
        raise InvalidRequestError(f"Unsupported report: {key}", code="UNKNOWN_REPORT_KEY")

    notes = list(definition.notes)
    if key in SNAPSHOT_REPORT_KEYS:
        notes.append("Snapshot counts describe the state at report generation time.")
    return ReportResult(
        report_key=definition.key,
        title=definition.title,
        category=definition.category,
        generated_at=datetime.now(UTC),
        period_start=period.start_date,
        period_end=period.end_date,
        timezone=period.timezone,
        academic_year_id=period.academic_year_id,
        cohort_id=query.cohort_id,
        academic_class_id=query.academic_class_id,
        metrics=metrics,
        metric_definitions=definition.metrics,
        breakdowns=breakdowns,
        data_sources=definition.data_sources,
        record_counts=record_counts,
        deterministic=True,
        notes=notes,
    )


async def run_report(
    session: AsyncSession,
    ctx: RequestContext,
    report_key: str,
    query: ReportQuery | None = None,
) -> ReportResult:
    require_school(ctx)
    definition = get_definition(report_key)
    if definition is None:
        raise InvalidRequestError(
            f"Unknown report: {report_key}",
            code="UNKNOWN_REPORT_KEY",
            details={"supported_reports": sorted(_definition_keys())},
        )
    _require_permission(ctx, definition.required_permission)
    query = query or ReportQuery()
    period = await resolve_period(session, ctx, query)
    return await _compute_report(session, ctx, definition, period, query)


def _definition_keys() -> list[str]:
    return [definition.key for definition in list_definitions()]


async def get_definitions(ctx: RequestContext) -> list[ReportDefinition]:
    require_school(ctx)
    _require_permission(ctx, P_REPORT_READ.code)
    return list_definitions()


async def validate_export(
    session: AsyncSession,
    ctx: RequestContext,
    report_key: str,
    query: ReportQuery | None = None,
) -> None:
    require_school(ctx)
    _require_permission(ctx, P_REPORT_READ.code)
    _require_permission(ctx, P_REPORT_EXPORT.code)
    definition = get_definition(report_key)
    if definition is None:
        raise InvalidRequestError(
            f"Unknown report: {report_key}",
            code="UNKNOWN_REPORT_KEY",
            details={"supported_reports": sorted(_definition_keys())},
        )
    await resolve_period(session, ctx, query or ReportQuery())


def render_report_csv(result: ReportResult) -> tuple[bytes, int]:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "report_key",
            "period_start",
            "period_end",
            "timezone",
            "section",
            "key",
            "label",
            "value",
        ]
    )
    metric_labels = {m.key: m.label for m in result.metric_definitions}
    rows = 0
    for metric_key, value in result.metrics.items():
        writer.writerow(
            [
                result.report_key,
                result.period_start.isoformat(),
                result.period_end.isoformat(),
                result.timezone,
                "metric",
                metric_key,
                metric_labels.get(metric_key, metric_key),
                value,
            ]
        )
        rows += 1
    for section, items in result.breakdowns.items():
        for index, item in enumerate(items):
            for field, value in item.items():
                writer.writerow(
                    [
                        result.report_key,
                        result.period_start.isoformat(),
                        result.period_end.isoformat(),
                        result.timezone,
                        f"breakdown.{section}",
                        f"{index}.{field}",
                        field,
                        value,
                    ]
                )
                rows += 1
    return output.getvalue().encode("utf-8"), rows


async def generate_csv(
    session: AsyncSession,
    ctx: RequestContext,
    report_key: str,
    query: ReportQuery | None = None,
) -> tuple[bytes, int]:
    require_school(ctx)
    definition = get_definition(report_key)
    if definition is None:
        raise InvalidRequestError(
            f"Unknown report: {report_key}",
            code="UNKNOWN_REPORT_KEY",
        )
    _require_permission(ctx, P_REPORT_READ.code)
    _require_permission(ctx, P_REPORT_EXPORT.code)
    query = query or ReportQuery()
    period = await resolve_period(session, ctx, query)
    result = await _compute_report(session, ctx, definition, period, query)
    return render_report_csv(result)


async def _insight_metrics(
    session: AsyncSession,
    ctx: RequestContext,
    period: Period,
    query: ReportQuery,
) -> dict[str, dict[str, int | float]]:
    school_id = require_school(ctx)
    attendance = await repository.attendance_summary(
        session,
        school_id,
        period,
        cohort_id=query.cohort_id,
        academic_class_id=query.academic_class_id,
    )
    hr_metrics, _ = await repository.hr_summary(session, school_id, period)
    operations = await repository.operations_summary(session, school_id, period)
    quality = await repository.data_quality_summary(
        session, school_id, ctx.organization_id or "", period
    )
    return {
        "attendance_summary": attendance,
        "hr_summary": hr_metrics,
        "operations_summary": operations,
        "data_quality_summary": quality,
    }


async def list_insights(
    session: AsyncSession,
    ctx: RequestContext,
    query: ReportQuery | None = None,
) -> list[Insight]:
    require_school(ctx)
    _require_permission(ctx, P_INSIGHT_LIST.code)
    query = query or ReportQuery()
    period = await resolve_period(session, ctx, query)
    metrics = await _insight_metrics(session, ctx, period, query)
    return build_insights(
        metrics,
        generated_at=datetime.now(UTC),
        period_start=period.start_date,
        period_end=period.end_date,
    )


async def get_overview(
    session: AsyncSession,
    ctx: RequestContext,
    query: ReportQuery | None = None,
) -> OverviewResponse:
    require_school(ctx)
    _require_permission(ctx, P_DASHBOARD_READ.code)
    query = query or ReportQuery()
    definition = get_definition("school_overview")
    assert definition is not None
    period = await resolve_period(session, ctx, query)
    report = await _compute_report(session, ctx, definition, period, query)
    metrics = await _insight_metrics(session, ctx, period, query)
    insights = build_insights(
        metrics,
        generated_at=datetime.now(UTC),
        period_start=period.start_date,
        period_end=period.end_date,
    )
    return OverviewResponse(report=report, insights=insights)
