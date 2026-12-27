"""0035 - Communication domain hardening (Phase 5).

Adds:
* announcements.scheduled_at + SCHEDULED lifecycle status
* announcement target type STUDENT + duplicate target protection
* announcement_recipients delivery snapshot (school-scoped RLS)
* notifications.dedupe_key unique constraint
* notification_preferences, notification_deliveries, notification_delivery_attempts
  (org-scoped RLS)
* documents entity/document type support for ANNOUNCEMENT attachments
* new audit actions for scheduling, expiry, and notification preferences
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op
from app.db.rls import (
    drop_policy_sql,
    org_scoped_policy_sql,
    school_scoped_policy_sql,
)

revision = "0035_communication"
down_revision = "0034_school_calendar"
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


def _replace_action_constraint(actions: tuple[str, ...]) -> None:
    op.execute("ALTER TABLE audit_logs DROP CONSTRAINT IF EXISTS ck_audit_logs_action")
    values = ", ".join(f"'{action}'" for action in actions)
    op.execute(
        "ALTER TABLE audit_logs ADD CONSTRAINT ck_audit_logs_action "
        f"CHECK (action IN ({values}))"
    )


def upgrade() -> None:
    # --- announcements ------------------------------------------------------
    op.add_column(
        "announcements",
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute("ALTER TABLE announcements DROP CONSTRAINT IF EXISTS ck_announcements_status")
    op.execute(
        "ALTER TABLE announcements DROP CONSTRAINT IF EXISTS ck_announcements_ck_announcements_status"
    )
    op.execute(
        "ALTER TABLE announcements ADD CONSTRAINT ck_announcements_status "
        "CHECK (status IN ('DRAFT', 'SCHEDULED', 'PUBLISHED', 'EXPIRED', 'ARCHIVED'))"
    )
    op.create_index(
        "ix_announcements_school_status_scheduled",
        "announcements",
        ["school_id", "status", "scheduled_at"],
    )

    op.execute(
        "ALTER TABLE announcement_targets DROP CONSTRAINT IF EXISTS ck_announcement_targets_target_type"
    )
    op.execute(
        "ALTER TABLE announcement_targets DROP CONSTRAINT IF EXISTS "
        "ck_announcement_targets_ck_announcement_targets_target_type"
    )
    op.execute(
        "ALTER TABLE announcement_targets ADD CONSTRAINT ck_announcement_targets_target_type "
        "CHECK (target_type IN ('SCHOOL', 'CLASS', 'COHORT', 'ROLE', 'STUDENT'))"
    )
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_announcement_targets_announcement_type_id
        ON announcement_targets (announcement_id, target_type, target_id)
        NULLS NOT DISTINCT
        """
    )

    # --- announcement_recipients -------------------------------------------
    op.create_table(
        "announcement_recipients",
        sa.Column("id", sa.String(26), nullable=False),
        sa.Column("announcement_id", sa.String(26), nullable=False),
        sa.Column("user_id", sa.String(26), nullable=False),
        sa.Column("school_id", sa.String(26), nullable=False),
        sa.Column("organization_id", sa.String(26), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["announcement_id"], ["announcements.id"],
            name=op.f("fk_announcement_recipients_announcement_id_announcements"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["school_id"], ["schools.id"],
            name=op.f("fk_announcement_recipients_school_id_schools"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"],
            name=op.f("fk_announcement_recipients_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "announcement_id", "user_id",
            name="uq_announcement_recipients_announcement_user",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_announcement_recipients")),
    )
    op.create_index(
        op.f("ix_announcement_recipients_announcement_id"),
        "announcement_recipients", ["announcement_id"],
    )
    op.create_index(op.f("ix_announcement_recipients_user_id"), "announcement_recipients", ["user_id"])
    op.create_index(op.f("ix_announcement_recipients_school_id"), "announcement_recipients", ["school_id"])
    op.create_index(
        "ix_announcement_recipients_school_user",
        "announcement_recipients", ["school_id", "user_id"],
    )

    # --- notifications ------------------------------------------------------
    op.add_column("notifications", sa.Column("dedupe_key", sa.String(200), nullable=True))
    op.create_unique_constraint("uq_notifications_dedupe_key", "notifications", ["dedupe_key"])
    op.create_index(op.f("ix_notifications_school_id"), "notifications", ["school_id"])

    op.create_table(
        "notification_preferences",
        sa.Column("id", sa.String(26), nullable=False),
        sa.Column("user_id", sa.String(26), nullable=False),
        sa.Column("organization_id", sa.String(26), nullable=False),
        sa.Column("school_id", sa.String(26), nullable=True),
        sa.Column("notification_type", sa.String(50), nullable=False),
        sa.Column("channel", sa.String(20), nullable=False, server_default="INAPP"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "notification_type IN ('ANNOUNCEMENT', 'ATTENDANCE', 'ENROLLMENT', 'SYSTEM')",
            name="ck_notification_preferences_type",
        ),
        sa.CheckConstraint(
            "channel IN ('INAPP', 'EMAIL', 'SMS')",
            name="ck_notification_preferences_channel",
        ),
        sa.UniqueConstraint(
            "user_id", "organization_id", "school_id", "notification_type", "channel",
            name="uq_notification_preferences_scope",
            postgresql_nulls_not_distinct=True,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notification_preferences")),
    )
    op.create_index(op.f("ix_notification_preferences_user_id"), "notification_preferences", ["user_id"])
    op.create_index(
        op.f("ix_notification_preferences_organization_id"), "notification_preferences", ["organization_id"]
    )
    op.create_index(op.f("ix_notification_preferences_school_id"), "notification_preferences", ["school_id"])

    op.create_table(
        "notification_deliveries",
        sa.Column("id", sa.String(26), nullable=False),
        sa.Column("user_id", sa.String(26), nullable=False),
        sa.Column("organization_id", sa.String(26), nullable=False),
        sa.Column("school_id", sa.String(26), nullable=True),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("notification_type", sa.String(50), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("related_entity_type", sa.String(100), nullable=True),
        sa.Column("related_entity_id", sa.String(26), nullable=True),
        sa.Column("idempotency_key", sa.String(200), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="PENDING"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("locked_by", sa.String(128), nullable=True),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "channel IN ('INAPP', 'EMAIL', 'SMS')",
            name="ck_notification_deliveries_channel",
        ),
        sa.CheckConstraint(
            "notification_type IN ('ANNOUNCEMENT', 'ATTENDANCE', 'ENROLLMENT', 'SYSTEM')",
            name="ck_notification_deliveries_type",
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'PROCESSING', 'SENT', 'RETRYING', 'FAILED', 'SKIPPED', 'DEAD_LETTERED')",
            name="ck_notification_deliveries_status",
        ),
        sa.UniqueConstraint("idempotency_key", name="uq_notification_deliveries_idempotency_key"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notification_deliveries")),
    )
    op.create_index(op.f("ix_notification_deliveries_user_id"), "notification_deliveries", ["user_id"])
    op.create_index(
        op.f("ix_notification_deliveries_organization_id"), "notification_deliveries", ["organization_id"]
    )
    op.create_index(op.f("ix_notification_deliveries_school_id"), "notification_deliveries", ["school_id"])
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_notification_deliveries_due
        ON notification_deliveries (next_attempt_at)
        WHERE status IN ('PENDING', 'RETRYING', 'FAILED')
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_notification_deliveries_lock
        ON notification_deliveries (locked_at)
        WHERE status = 'PROCESSING'
        """
    )

    op.create_table(
        "notification_delivery_attempts",
        sa.Column("id", sa.String(26), nullable=False),
        sa.Column("delivery_id", sa.String(26), nullable=False),
        sa.Column("organization_id", sa.String(26), nullable=False),
        sa.Column("school_id", sa.String(26), nullable=True),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("provider_name", sa.String(80), nullable=True),
        sa.Column("provider_message_id", sa.String(200), nullable=True),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["delivery_id"], ["notification_deliveries.id"],
            name=op.f("fk_notification_delivery_attempts_delivery_id_notification_deliveries"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notification_delivery_attempts")),
    )
    op.create_index(
        op.f("ix_notification_delivery_attempts_delivery_id"),
        "notification_delivery_attempts", ["delivery_id"],
    )
    op.create_index(
        op.f("ix_notification_delivery_attempts_organization_id"),
        "notification_delivery_attempts", ["organization_id"],
    )
    op.create_index(
        op.f("ix_notification_delivery_attempts_school_id"),
        "notification_delivery_attempts", ["school_id"],
    )

    # --- documents: announcement attachments --------------------------------
    op.execute("ALTER TABLE documents DROP CONSTRAINT IF EXISTS ck_documents_entity_type")
    op.execute(
        "ALTER TABLE documents ADD CONSTRAINT ck_documents_entity_type "
        "CHECK (entity_type IN ('STUDENT', 'TEACHER', 'PARENT', 'SCHOOL', 'ANNOUNCEMENT'))"
    )
    op.execute("ALTER TABLE documents DROP CONSTRAINT IF EXISTS ck_documents_document_type")
    op.execute(
        "ALTER TABLE documents ADD CONSTRAINT ck_documents_document_type CHECK (document_type IN ("
        "'PHOTO', 'ID_PROOF', 'BIRTH_CERTIFICATE', 'CERTIFICATE', 'TRANSCRIPT', "
        "'REPORT_CARD', 'ATTACHMENT', 'OTHER'))"
    )

    # --- RLS ----------------------------------------------------------------
    for stmt in school_scoped_policy_sql("announcement_recipients", fail_closed=True):
        op.execute(stmt)
    for table in (
        "notification_preferences",
        "notification_deliveries",
        "notification_delivery_attempts",
    ):
        for stmt in org_scoped_policy_sql(table, fail_closed=True):
            op.execute(stmt)

    # --- delivery claim helper ----------------------------------------------
    # Notification deliveries are RLS-protected. The worker must claim due rows
    # across tenants without bypassing RLS for regular reads; this narrow
    # SECURITY DEFINER function only atomically claims rows for the worker.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION claim_notification_deliveries(
            p_worker text,
            p_limit integer,
            p_lock_timeout integer
        )
        RETURNS TABLE (
            id varchar,
            user_id varchar,
            organization_id varchar,
            school_id varchar,
            channel varchar,
            notification_type varchar,
            title varchar,
            body text,
            related_entity_type varchar,
            related_entity_id varchar,
            idempotency_key varchar,
            attempts integer,
            max_attempts integer
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public
        AS $$
        BEGIN
            RETURN QUERY
            WITH due AS (
                SELECT d.id
                FROM notification_deliveries d
                WHERE d.status IN ('PENDING', 'RETRYING', 'FAILED')
                  AND (d.next_attempt_at IS NULL OR d.next_attempt_at <= now())
                  AND (d.locked_at IS NULL OR d.locked_at < now() - (p_lock_timeout || ' seconds')::interval)
                ORDER BY d.created_at
                LIMIT p_limit
                FOR UPDATE SKIP LOCKED
            )
            UPDATE notification_deliveries d
            SET status = 'PROCESSING',
                locked_by = p_worker,
                locked_at = now(),
                updated_at = now()
            FROM due
            WHERE d.id = due.id
            RETURNING d.id, d.user_id, d.organization_id, d.school_id, d.channel,
                      d.notification_type, d.title, d.body, d.related_entity_type,
                      d.related_entity_id, d.idempotency_key, d.attempts, d.max_attempts;
        END;
        $$;
        """
    )
    op.execute("REVOKE ALL ON FUNCTION claim_notification_deliveries(text, integer, integer) FROM PUBLIC")
    op.execute(
        "GRANT EXECUTE ON FUNCTION claim_notification_deliveries(text, integer, integer) TO app_user"
    )

    # --- audit actions ------------------------------------------------------
    _replace_action_constraint(ACTIONS)


def downgrade() -> None:
    op.execute(
        "DROP FUNCTION IF EXISTS claim_notification_deliveries(text, integer, integer)"
    )
    for table in (
        "notification_delivery_attempts",
        "notification_deliveries",
        "notification_preferences",
    ):
        for stmt in drop_policy_sql(table):
            op.execute(stmt)
    for stmt in drop_policy_sql("announcement_recipients"):
        op.execute(stmt)

    op.drop_table("notification_delivery_attempts")
    op.drop_table("notification_deliveries")
    op.drop_table("notification_preferences")

    op.drop_index(op.f("ix_notifications_school_id"), table_name="notifications")
    op.drop_constraint("uq_notifications_dedupe_key", "notifications", type_="unique")
    op.drop_column("notifications", "dedupe_key")

    op.drop_table("announcement_recipients")

    op.execute("DROP INDEX IF EXISTS uq_announcement_targets_announcement_type_id")
    op.execute(
        "ALTER TABLE announcement_targets DROP CONSTRAINT IF EXISTS ck_announcement_targets_target_type"
    )
    op.execute(
        "ALTER TABLE announcement_targets ADD CONSTRAINT ck_announcement_targets_target_type "
        "CHECK (target_type IN ('SCHOOL', 'CLASS', 'COHORT', 'ROLE'))"
    )
    op.drop_index("ix_announcements_school_status_scheduled", table_name="announcements")
    op.execute("ALTER TABLE announcements DROP CONSTRAINT IF EXISTS ck_announcements_status")
    op.execute(
        "ALTER TABLE announcements ADD CONSTRAINT ck_announcements_status "
        "CHECK (status IN ('DRAFT', 'PUBLISHED', 'EXPIRED', 'ARCHIVED'))"
    )
    op.drop_column("announcements", "scheduled_at")

    # Documents constraints back to 0020 vocabulary.
    op.execute("ALTER TABLE documents DROP CONSTRAINT IF EXISTS ck_documents_entity_type")
    op.execute(
        "ALTER TABLE documents ADD CONSTRAINT ck_documents_entity_type "
        "CHECK (entity_type IN ('STUDENT', 'TEACHER', 'PARENT', 'SCHOOL'))"
    )
    op.execute("ALTER TABLE documents DROP CONSTRAINT IF EXISTS ck_documents_document_type")
    op.execute(
        "ALTER TABLE documents ADD CONSTRAINT ck_documents_document_type CHECK (document_type IN ("
        "'PHOTO', 'ID_PROOF', 'BIRTH_CERTIFICATE', 'CERTIFICATE', 'TRANSCRIPT', "
        "'REPORT_CARD', 'OTHER'))"
    )
