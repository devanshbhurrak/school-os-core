"""0034 - School calendar, working days, exceptions and events.

Creates the school calendar domain on top of the Phase 3 academic-year
lifecycle:

* school_calendars        one active calendar per school + academic year
* working_day_rules       effective-dated weekly working-day configuration
* calendar_exceptions     one date-specific exception per calendar per date
* school_events           informational school events (never change working days)
* attendance_sessions     adds is_exceptional / exceptional_reason
* audit_logs              registers the new calendar audit actions
* RLS                     school-scoped tenant_isolation policies for new tables
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op
from app.db.rls import school_scoped_policy_sql

revision = "0034_school_calendar"
down_revision = "0033_academic_year_integrity"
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
    "ANNOUNCEMENT_ARCHIVED",
    "ANNOUNCEMENT_CREATED",
    "ANNOUNCEMENT_DELETED",
    "ANNOUNCEMENT_PUBLISHED",
    "ANNOUNCEMENT_UPDATED",
    "ATTENDANCE_EXCEPTIONAL_SESSION_CREATED",
    "ATTENDANCE_RECORD_UPDATED",
    "ATTENDANCE_SESSION_AMENDED",
    "ATTENDANCE_SESSION_BULK_UPDATED",
    "ATTENDANCE_SESSION_CREATED",
    "ATTENDANCE_SESSION_DELETED",
    "ATTENDANCE_SESSION_SUBMITTED",
    "ATTENDANCE_SESSION_UPDATED",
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
    "DOCUMENT_CONFIRMED",
    "DOCUMENT_DELETED",
    "DOCUMENT_DOWNLOADED",
    "DOCUMENT_UPLOAD_REQUESTED",
    "ENROLLMENT_CREATED",
    "ENROLLMENT_DELETED",
    "ENROLLMENT_PROMOTED",
    "ENROLLMENT_UPDATED",
    "IMPORT_JOB_COMPLETED",
    "IMPORT_JOB_CREATED",
    "IMPORT_JOB_FAILED",
    "LOGIN_SUCCESS",
    "LOGOUT",
    "MEMBERSHIP_CREATED",
    "MEMBERSHIP_ENDED",
    "MEMBERSHIP_UPDATED",
    "NOTIFICATION_CREATED",
    "NOTIFICATION_DELETED",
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
    "USER_CREATED",
    "USER_DELETED",
    "USER_GRANTED_PLATFORM_ADMIN",
    "USER_REVOKED_PLATFORM_ADMIN",
    "USER_UPDATED",
)


RLS_TABLES = (
    "school_calendars",
    "working_day_rules",
    "calendar_exceptions",
    "school_events",
)


def _replace_action_constraint(actions: tuple[str, ...]) -> None:
    op.execute("ALTER TABLE audit_logs DROP CONSTRAINT IF EXISTS ck_audit_logs_action")
    values = ", ".join(f"'{action}'" for action in actions)
    op.execute(
        "ALTER TABLE audit_logs ADD CONSTRAINT ck_audit_logs_action "
        f"CHECK (action IN ({values}))"
    )


def upgrade() -> None:
    op.create_table(
        "school_calendars",
        sa.Column("id", sa.String(26), nullable=False),
        sa.Column("school_id", sa.String(26), nullable=False),
        sa.Column("organization_id", sa.String(26), nullable=False),
        sa.Column("academic_year_id", sa.String(26), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="ACTIVE"),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_by_id", sa.String(26), nullable=True),
        sa.Column("updated_by_id", sa.String(26), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["academic_year_id"], ["academic_years.id"], ondelete="RESTRICT"),
        sa.CheckConstraint("status IN ('ACTIVE', 'ARCHIVED')", name=op.f("ck_school_calendars_status")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_school_calendars")),
    )
    op.create_index(op.f("ix_school_calendars_school_id"), "school_calendars", ["school_id"])
    op.create_index(op.f("ix_school_calendars_organization_id"), "school_calendars", ["organization_id"])
    op.create_index(op.f("ix_school_calendars_academic_year_id"), "school_calendars", ["academic_year_id"])
    op.create_index(
        "uq_school_calendars_school_year_active",
        "school_calendars",
        ["school_id", "academic_year_id"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    op.create_table(
        "working_day_rules",
        sa.Column("id", sa.String(26), nullable=False),
        sa.Column("school_id", sa.String(26), nullable=False),
        sa.Column("organization_id", sa.String(26), nullable=False),
        sa.Column("calendar_id", sa.String(26), nullable=False),
        sa.Column("weekday", sa.SmallInteger(), nullable=False),
        sa.Column("is_working", sa.Boolean(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("created_by_id", sa.String(26), nullable=True),
        sa.Column("updated_by_id", sa.String(26), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["calendar_id"], ["school_calendars.id"], ondelete="RESTRICT"),
        sa.CheckConstraint("weekday >= 0 AND weekday <= 6", name=op.f("ck_working_day_rules_weekday_range")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_working_day_rules")),
    )
    op.create_index(op.f("ix_working_day_rules_school_id"), "working_day_rules", ["school_id"])
    op.create_index(
        "uq_working_day_rules_calendar_weekday_effective",
        "working_day_rules",
        ["calendar_id", "weekday", "effective_from"],
        unique=True,
    )
    op.create_index(
        "ix_working_day_rules_calendar_effective",
        "working_day_rules",
        ["calendar_id", "effective_from"],
    )

    op.create_table(
        "calendar_exceptions",
        sa.Column("id", sa.String(26), nullable=False),
        sa.Column("school_id", sa.String(26), nullable=False),
        sa.Column("organization_id", sa.String(26), nullable=False),
        sa.Column("calendar_id", sa.String(26), nullable=False),
        sa.Column("exception_date", sa.Date(), nullable=False),
        sa.Column("exception_type", sa.String(30), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_by_id", sa.String(26), nullable=True),
        sa.Column("updated_by_id", sa.String(26), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["calendar_id"], ["school_calendars.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "exception_type IN ('PUBLIC_HOLIDAY', 'SCHOOL_HOLIDAY', 'SPECIAL_WORKING_DAY', 'HALF_DAY')",
            name=op.f("ck_calendar_exceptions_exception_type"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_calendar_exceptions")),
    )
    op.create_index(op.f("ix_calendar_exceptions_school_id"), "calendar_exceptions", ["school_id"])
    op.create_index(
        "uq_calendar_exceptions_calendar_date_active",
        "calendar_exceptions",
        ["calendar_id", "exception_date"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_calendar_exceptions_school_date",
        "calendar_exceptions",
        ["school_id", "exception_date"],
    )

    op.create_table(
        "school_events",
        sa.Column("id", sa.String(26), nullable=False),
        sa.Column("school_id", sa.String(26), nullable=False),
        sa.Column("organization_id", sa.String(26), nullable=False),
        sa.Column("academic_year_id", sa.String(26), nullable=True),
        sa.Column("calendar_id", sa.String(26), nullable=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.String(1000), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("category", sa.String(30), nullable=False, server_default="GENERAL"),
        sa.Column("visibility", sa.String(20), nullable=False, server_default="SCHOOL"),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_by_id", sa.String(26), nullable=True),
        sa.Column("updated_by_id", sa.String(26), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["academic_year_id"], ["academic_years.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["calendar_id"], ["school_calendars.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "category IN ('GENERAL', 'EXAM', 'SPORTS', 'CULTURAL', 'MEETING', 'HOLIDAY', 'OTHER')",
            name=op.f("ck_school_events_category"),
        ),
        sa.CheckConstraint(
            "visibility IN ('SCHOOL', 'STAFF', 'ADMIN')",
            name=op.f("ck_school_events_visibility"),
        ),
        sa.CheckConstraint("end_date >= start_date", name=op.f("ck_school_events_valid_date_range")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_school_events")),
    )
    op.create_index(op.f("ix_school_events_school_id"), "school_events", ["school_id"])
    op.create_index(op.f("ix_school_events_academic_year_id"), "school_events", ["academic_year_id"])
    op.create_index("ix_school_events_school_dates", "school_events", ["school_id", "start_date", "end_date"])

    for table in RLS_TABLES:
        for stmt in school_scoped_policy_sql(table, fail_closed=True):
            op.execute(stmt)

    # Attendance: record authorized exceptional sessions on non-working days.
    op.add_column(
        "attendance_sessions",
        sa.Column("is_exceptional", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "attendance_sessions",
        sa.Column("exceptional_reason", sa.String(500), nullable=True),
    )

    _replace_action_constraint(ACTIONS)


def downgrade() -> None:
    op.drop_column("attendance_sessions", "exceptional_reason")
    op.drop_column("attendance_sessions", "is_exceptional")

    for table in reversed(RLS_TABLES):
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}")

    op.drop_index("ix_school_events_school_dates", table_name="school_events")
    op.drop_index(op.f("ix_school_events_academic_year_id"), table_name="school_events")
    op.drop_index(op.f("ix_school_events_school_id"), table_name="school_events")
    op.drop_table("school_events")

    op.drop_index("ix_calendar_exceptions_school_date", table_name="calendar_exceptions")
    op.drop_index("uq_calendar_exceptions_calendar_date_active", table_name="calendar_exceptions")
    op.drop_index(op.f("ix_calendar_exceptions_school_id"), table_name="calendar_exceptions")
    op.drop_table("calendar_exceptions")

    op.drop_index("ix_working_day_rules_calendar_effective", table_name="working_day_rules")
    op.drop_index("uq_working_day_rules_calendar_weekday_effective", table_name="working_day_rules")
    op.drop_index(op.f("ix_working_day_rules_school_id"), table_name="working_day_rules")
    op.drop_table("working_day_rules")

    op.drop_index("uq_school_calendars_school_year_active", table_name="school_calendars")
    op.drop_index(op.f("ix_school_calendars_academic_year_id"), table_name="school_calendars")
    op.drop_index(op.f("ix_school_calendars_organization_id"), table_name="school_calendars")
    op.drop_index(op.f("ix_school_calendars_school_id"), table_name="school_calendars")
    op.drop_table("school_calendars")

    # Keep the expanded audit-action constraint on downgrade: old audit rows may
    # already reference the calendar actions, and dropping them loses history.
