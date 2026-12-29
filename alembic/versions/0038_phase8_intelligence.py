"""0038 - Intelligence, AI and Automation (Phase 8).

Creates:
* automations and automation_runs
* school-scoped fail-closed RLS policies for both new tables
* expanded audit action vocabulary for AI and automation
* expanded export job report types (INTELLIGENCE_REPORT)
* expanded notification type vocabulary (AUTOMATION)
"""
from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op
from app.db.rls import drop_policy_sql, school_scoped_policy_sql

revision = "0038_phase8_intelligence"
down_revision = "0037_school_operations"
branch_labels = None
depends_on = None

ACTIONS = (
    "ACADEMIC_CLASS_CREATED",
    "ACADEMIC_CLASS_DELETED",
    "ACADEMIC_CLASS_UPDATED",
    "ACADEMIC_TERM_CREATED",
    "ACADEMIC_TERM_DELETED",
    "ACADEMIC_TERM_UPDATED",
    "ACADEMIC_YEAR_ACTIVATED",
    "ACADEMIC_YEAR_ARCHIVED",
    "ACADEMIC_YEAR_CLOSING_STARTED",
    "ACADEMIC_YEAR_CREATED",
    "ACADEMIC_YEAR_DELETED",
    "ACADEMIC_YEAR_UPDATED",
    "ADDRESS_CREATED",
    "ADDRESS_DELETED",
    "ADDRESS_UPDATED",
    "AI_ASSISTANT_QUERIED",
    "AI_PROVIDER_FALLBACK",
    "AI_SUMMARY_GENERATED",
    "ANNOUNCEMENT_ARCHIVED",
    "ANNOUNCEMENT_CREATED",
    "ANNOUNCEMENT_DELETED",
    "ANNOUNCEMENT_EXPIRED",
    "ANNOUNCEMENT_PUBLISHED",
    "ANNOUNCEMENT_SCHEDULED",
    "ANNOUNCEMENT_UPDATED",
    "ATTENDANCE_EXCEPTIONAL_SESSION_CREATED",
    "ATTENDANCE_RECORD_UPDATED",
    "ATTENDANCE_SESSION_AMENDED",
    "ATTENDANCE_SESSION_BULK_UPDATED",
    "ATTENDANCE_SESSION_CREATED",
    "ATTENDANCE_SESSION_DELETED",
    "ATTENDANCE_SESSION_SUBMITTED",
    "ATTENDANCE_SESSION_UPDATED",
    "AUTOMATION_ACTIVATED",
    "AUTOMATION_ARCHIVED",
    "AUTOMATION_CREATED",
    "AUTOMATION_EXECUTED",
    "AUTOMATION_EXECUTION_FAILED",
    "AUTOMATION_PAUSED",
    "AUTOMATION_UPDATED",
    "CALENDAR_ARCHIVED",
    "CALENDAR_BULK_EXCEPTIONS_CREATED",
    "CALENDAR_CREATED",
    "CALENDAR_EVENT_CREATED",
    "CALENDAR_EVENT_DELETED",
    "CALENDAR_EVENT_UPDATED",
    "CALENDAR_EXCEPTION_CREATED",
    "CALENDAR_EXCEPTION_DELETED",
    "CALENDAR_EXCEPTION_UPDATED",
    "CALENDAR_UPDATED",
    "CALENDAR_WEEKLY_PATTERN_UPDATED",
    "CLASS_SUBJECT_CREATED",
    "CLASS_SUBJECT_DELETED",
    "COHORT_CREATED",
    "COHORT_DELETED",
    "COHORT_UPDATED",
    "CONTACT_CREATED",
    "CONTACT_DELETED",
    "CONTACT_UPDATED",
    "DEPARTMENT_ARCHIVED",
    "DEPARTMENT_CREATED",
    "DEPARTMENT_UPDATED",
    "DESIGNATION_ARCHIVED",
    "DESIGNATION_CREATED",
    "DESIGNATION_UPDATED",
    "DOCUMENT_CONFIRMED",
    "DOCUMENT_DELETED",
    "DOCUMENT_DOWNLOADED",
    "DOCUMENT_UPLOAD_REQUESTED",
    "EMPLOYEE_ARCHIVED",
    "EMPLOYEE_ASSIGNMENT_CREATED",
    "EMPLOYEE_ASSIGNMENT_ENDED",
    "EMPLOYEE_ASSIGNMENT_UPDATED",
    "EMPLOYEE_CREATED",
    "EMPLOYEE_DOCUMENT_CONFIRMED",
    "EMPLOYEE_DOCUMENT_DELETED",
    "EMPLOYEE_DOCUMENT_DOWNLOADED",
    "EMPLOYEE_DOCUMENT_UPLOAD_REQUESTED",
    "EMPLOYEE_SENSITIVE_ACCESSED",
    "EMPLOYEE_UPDATED",
    "ENROLLMENT_CREATED",
    "ENROLLMENT_DELETED",
    "ENROLLMENT_PROMOTED",
    "ENROLLMENT_UPDATED",
    "HOSTEL_ALLOCATION_CREATED",
    "HOSTEL_ALLOCATION_ENDED",
    "HOSTEL_ALLOCATION_TRANSFERRED",
    "HOSTEL_ARCHIVED",
    "HOSTEL_BED_ARCHIVED",
    "HOSTEL_BED_CREATED",
    "HOSTEL_BED_UPDATED",
    "HOSTEL_CREATED",
    "HOSTEL_ROOM_ARCHIVED",
    "HOSTEL_ROOM_CREATED",
    "HOSTEL_ROOM_UPDATED",
    "HOSTEL_UPDATED",
    "IMPORT_JOB_COMPLETED",
    "IMPORT_JOB_CREATED",
    "IMPORT_JOB_FAILED",
    "INVENTORY_ASSET_ARCHIVED",
    "INVENTORY_ASSET_ASSIGNED",
    "INVENTORY_ASSET_ASSIGNMENT_ENDED",
    "INVENTORY_ASSET_CREATED",
    "INVENTORY_ASSET_EVENT_CREATED",
    "INVENTORY_ASSET_UPDATED",
    "INVENTORY_CATEGORY_ARCHIVED",
    "INVENTORY_CATEGORY_CREATED",
    "INVENTORY_CATEGORY_UPDATED",
    "INVENTORY_ITEM_ARCHIVED",
    "INVENTORY_ITEM_CREATED",
    "INVENTORY_ITEM_UPDATED",
    "INVENTORY_LOCATION_ARCHIVED",
    "INVENTORY_LOCATION_CREATED",
    "INVENTORY_LOCATION_UPDATED",
    "INVENTORY_STOCK_MOVEMENT_CREATED",
    "LEAVE_APPLICATION_APPROVED",
    "LEAVE_APPLICATION_CANCELLED",
    "LEAVE_APPLICATION_CREATED",
    "LEAVE_APPLICATION_REJECTED",
    "LEAVE_APPLICATION_UPDATED",
    "LEAVE_APPLICATION_WITHDRAWN",
    "LEAVE_POLICY_CREATED",
    "LEAVE_POLICY_UPDATED",
    "LEAVE_TYPE_ARCHIVED",
    "LEAVE_TYPE_CREATED",
    "LEAVE_TYPE_UPDATED",
    "LIBRARY_BOOK_ARCHIVED",
    "LIBRARY_BOOK_CREATED",
    "LIBRARY_BOOK_UPDATED",
    "LIBRARY_COPY_CREATED",
    "LIBRARY_COPY_UPDATED",
    "LIBRARY_LOAN_CREATED",
    "LIBRARY_LOAN_RENEWED",
    "LIBRARY_LOAN_RETURNED",
    "LIBRARY_POLICY_CREATED",
    "LIBRARY_POLICY_UPDATED",
    "LIBRARY_RESERVATION_CANCELLED",
    "LIBRARY_RESERVATION_CREATED",
    "LIBRARY_RESERVATION_FULFILLED",
    "LOGIN_SUCCESS",
    "LOGOUT",
    "MEMBERSHIP_CREATED",
    "MEMBERSHIP_ENDED",
    "MEMBERSHIP_UPDATED",
    "NOTIFICATION_CREATED",
    "NOTIFICATION_DELETED",
    "NOTIFICATION_PREFERENCES_UPDATED",
    "NOTIFICATION_UPDATED",
    "ORGANIZATION_CREATED",
    "ORGANIZATION_DELETED",
    "ORGANIZATION_UPDATED",
    "PARENT_CREATED",
    "PARENT_DELETED",
    "PARENT_UPDATED",
    "PASSWORD_CHANGED",
    "PASSWORD_RESET_CONFIRMED",
    "PASSWORD_RESET_REQUESTED",
    "PERIOD_DEFINITION_CREATED",
    "PERIOD_DEFINITION_DELETED",
    "PERIOD_DEFINITION_UPDATED",
    "PERSON_CREATED",
    "PERSON_DELETED",
    "PERSON_MERGED",
    "PERSON_UPDATED",
    "REPORT_EXPORTED",
    "ROLE_CREATED",
    "ROLE_DELETED",
    "ROLE_GRANTED",
    "ROLE_REVOKED",
    "ROLE_UPDATED",
    "SCHOOL_CREATED",
    "SCHOOL_DELETED",
    "SCHOOL_UPDATED",
    "STAFF_ATTENDANCE_CORRECTION_APPROVED",
    "STAFF_ATTENDANCE_CORRECTION_CREATED",
    "STAFF_ATTENDANCE_CORRECTION_REJECTED",
    "STAFF_ATTENDANCE_CREATED",
    "STAFF_ATTENDANCE_UPDATED",
    "STUDENT_CREATED",
    "STUDENT_DELETED",
    "STUDENT_GUARDIAN_CREATED",
    "STUDENT_GUARDIAN_DELETED",
    "STUDENT_GUARDIAN_UPDATED",
    "STUDENT_PARENT_LINKED",
    "STUDENT_PARENT_UNLINKED",
    "STUDENT_UPDATED",
    "SUBJECT_CREATED",
    "SUBJECT_DELETED",
    "SUBJECT_UPDATED",
    "TEACHER_ASSIGNED",
    "TEACHER_ASSIGNMENT_ENDED",
    "TEACHER_ASSIGNMENT_UPDATED",
    "TEACHER_CREATED",
    "TEACHER_DELETED",
    "TEACHER_UPDATED",
    "TIMETABLE_ARCHIVED",
    "TIMETABLE_CREATED",
    "TIMETABLE_PUBLISHED",
    "TIMETABLE_SLOT_CANCELLED",
    "TIMETABLE_SLOT_CREATED",
    "TIMETABLE_SLOT_UPDATED",
    "TIMETABLE_UPDATED",
    "TRANSPORT_ROUTE_ARCHIVED",
    "TRANSPORT_ROUTE_ASSIGNMENT_CREATED",
    "TRANSPORT_ROUTE_ASSIGNMENT_ENDED",
    "TRANSPORT_ROUTE_ASSIGNMENT_UPDATED",
    "TRANSPORT_ROUTE_CREATED",
    "TRANSPORT_ROUTE_UPDATED",
    "TRANSPORT_STOP_ARCHIVED",
    "TRANSPORT_STOP_CREATED",
    "TRANSPORT_STOP_UPDATED",
    "TRANSPORT_STUDENT_ASSIGNMENT_CREATED",
    "TRANSPORT_STUDENT_ASSIGNMENT_ENDED",
    "TRANSPORT_STUDENT_ASSIGNMENT_UPDATED",
    "TRANSPORT_VEHICLE_ARCHIVED",
    "TRANSPORT_VEHICLE_CREATED",
    "TRANSPORT_VEHICLE_UPDATED",
    "USER_CREATED",
    "USER_DELETED",
    "USER_GRANTED_PLATFORM_ADMIN",
    "USER_REVOKED_PLATFORM_ADMIN",
    "USER_UPDATED",
)

RLS_TABLES = ("automations", "automation_runs")


def _replace_check(table: str, name: str, expression: str) -> None:
    op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}")
    op.execute(
        f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({expression})"
    )


def upgrade() -> None:
    op.create_table(
        "automations",
        sa.Column("id", sa.String(26), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by_id", sa.String(26), nullable=True),
        sa.Column("updated_by_id", sa.String(26), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("school_id", sa.String(26), nullable=False),
        sa.Column("organization_id", sa.String(26), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("automation_type", sa.String(40), nullable=False),
        sa.Column("trigger_type", sa.String(20), nullable=False),
        sa.Column("schedule_frequency", sa.String(20), nullable=True),
        sa.Column("schedule_time", sa.String(5), nullable=True),
        sa.Column("schedule_day_of_week", sa.Integer(), nullable=True),
        sa.Column("schedule_day_of_month", sa.Integer(), nullable=True),
        sa.Column("event_name", sa.String(80), nullable=True),
        sa.Column("conditions", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("action_config", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("status", sa.String(20), nullable=False, server_default="DRAFT"),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "automation_type IN ('ATTENDANCE_SUMMARY_NOTICE', 'ATTENDANCE_EXCEPTION_ALERT', "
            "'PENDING_LEAVE_REMINDER', 'LOW_STOCK_ALERT')",
            name="ck_automations_type",
        ),
        sa.CheckConstraint(
            "trigger_type IN ('SCHEDULED', 'EVENT')",
            name="ck_automations_trigger_type",
        ),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'ACTIVE', 'PAUSED', 'ARCHIVED')",
            name="ck_automations_status",
        ),
        sa.CheckConstraint(
            "schedule_frequency IS NULL OR schedule_frequency IN ('DAILY', 'WEEKLY', 'MONTHLY')",
            name="ck_automations_schedule_frequency",
        ),
        sa.CheckConstraint(
            "schedule_time IS NULL OR schedule_time ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'",
            name="ck_automations_schedule_time_format",
        ),
        sa.CheckConstraint(
            "(trigger_type = 'SCHEDULED' AND schedule_frequency IS NOT NULL AND schedule_time IS NOT NULL) "
            "OR (trigger_type = 'EVENT' AND event_name IS NOT NULL)",
            name="ck_automations_trigger_schedule",
        ),
        sa.CheckConstraint(
            "(schedule_day_of_week IS NULL OR (schedule_day_of_week >= 0 AND schedule_day_of_week <= 6)) "
            "AND (schedule_day_of_month IS NULL OR (schedule_day_of_month >= 1 AND schedule_day_of_month <= 28))",
            name="ck_automations_schedule_day_range",
        ),
        sa.UniqueConstraint("school_id", "name", name="uq_automations_school_name"),
        sa.PrimaryKeyConstraint("id", name="pk_automations"),
    )
    op.create_index("ix_automations_school_id", "automations", ["school_id"])
    op.create_index("ix_automations_school_status", "automations", ["school_id", "status"])
    op.create_index(
        "ix_automations_school_next_run", "automations", ["school_id", "status", "next_run_at"]
    )

    op.create_table(
        "automation_runs",
        sa.Column("id", sa.String(26), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("automation_id", sa.String(26), nullable=False),
        sa.Column("school_id", sa.String(26), nullable=False),
        sa.Column("organization_id", sa.String(26), nullable=False),
        sa.Column("trigger_type", sa.String(20), nullable=False),
        sa.Column("occurrence_key", sa.String(120), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="RUNNING"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("result_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.ForeignKeyConstraint(["automation_id"], ["automations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "trigger_type IN ('SCHEDULED', 'EVENT')",
            name="ck_automation_runs_trigger_type",
        ),
        sa.CheckConstraint(
            "status IN ('RUNNING', 'SUCCEEDED', 'FAILED', 'SKIPPED')",
            name="ck_automation_runs_status",
        ),
        sa.UniqueConstraint(
            "automation_id", "occurrence_key", name="uq_automation_runs_occurrence"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_automation_runs"),
    )
    op.create_index("ix_automation_runs_automation_id", "automation_runs", ["automation_id"])
    op.create_index("ix_automation_runs_school_id", "automation_runs", ["school_id"])
    op.create_index(
        "ix_automation_runs_automation_created",
        "automation_runs",
        ["automation_id", "created_at"],
    )
    op.create_index(
        "ix_automation_runs_school_created", "automation_runs", ["school_id", "created_at"]
    )
    op.create_index(
        "ix_automation_runs_school_status", "automation_runs", ["school_id", "status"]
    )

    for table in RLS_TABLES:
        for stmt in school_scoped_policy_sql(table, fail_closed=True):
            op.execute(stmt)

    op.execute("ALTER TABLE audit_logs DROP CONSTRAINT IF EXISTS ck_audit_logs_action")
    op.execute("ALTER TABLE audit_logs DROP CONSTRAINT IF EXISTS ck_audit_logs_ck_audit_logs_action")
    values = ", ".join(f"'{action}'" for action in ACTIONS)
    op.execute(
        "ALTER TABLE audit_logs ADD CONSTRAINT ck_audit_logs_action "
        f"CHECK (action IN ({values}))"
    )

    _replace_check(
        "export_jobs",
        "ck_export_jobs_report_type",
        "report_type IN ('STUDENTS', 'TEACHERS', 'ATTENDANCE_SUMMARY', 'ENROLLMENTS', "
        "'INTELLIGENCE_REPORT')",
    )
    _replace_check(
        "notifications",
        "ck_notifications_type",
        "type IN ('ANNOUNCEMENT', 'ATTENDANCE', 'AUTOMATION', 'ENROLLMENT', 'SYSTEM')",
    )
    _replace_check(
        "notification_preferences",
        "ck_notification_preferences_type",
        "notification_type IN ('ANNOUNCEMENT', 'ATTENDANCE', 'AUTOMATION', 'ENROLLMENT', 'SYSTEM')",
    )
    _replace_check(
        "notification_deliveries",
        "ck_notification_deliveries_type",
        "notification_type IN ('ANNOUNCEMENT', 'ATTENDANCE', 'AUTOMATION', 'ENROLLMENT', 'SYSTEM')",
    )


def downgrade() -> None:
    for table in reversed(RLS_TABLES):
        for stmt in drop_policy_sql(table):
            op.execute(stmt)

    op.drop_index("ix_automation_runs_school_status", table_name="automation_runs")
    op.drop_index("ix_automation_runs_school_created", table_name="automation_runs")
    op.drop_index("ix_automation_runs_automation_created", table_name="automation_runs")
    op.drop_index("ix_automation_runs_school_id", table_name="automation_runs")
    op.drop_index("ix_automation_runs_automation_id", table_name="automation_runs")
    op.drop_table("automation_runs")

    op.drop_index("ix_automations_school_next_run", table_name="automations")
    op.drop_index("ix_automations_school_status", table_name="automations")
    op.drop_index("ix_automations_school_id", table_name="automations")
    op.drop_table("automations")

    # Expanded audit, export and notification constraints are intentionally kept
    # on downgrade: existing rows may already reference the new values, and
    # rewriting/deleting audit history is unacceptable.
