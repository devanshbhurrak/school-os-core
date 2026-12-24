"""0032 - Academic-year lifecycle states, single-active constraint, audit actions.

Maps legacy statuses (DRAFT -> PLANNED, CLOSED -> ARCHIVED), adds the
PLANNED/ACTIVE/CLOSING/ARCHIVED lifecycle check, enforces one ACTIVE academic
year per school with a partial unique index, and registers the new lifecycle
audit actions.
"""
from __future__ import annotations

from alembic import op

revision = "0032_academic_year_lifecycle"
down_revision = "0031_scoped_platform_admin"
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
    "ATTENDANCE_RECORD_UPDATED",
    "ATTENDANCE_SESSION_AMENDED",
    "ATTENDANCE_SESSION_BULK_UPDATED",
    "ATTENDANCE_SESSION_CREATED",
    "ATTENDANCE_SESSION_DELETED",
    "ATTENDANCE_SESSION_SUBMITTED",
    "ATTENDANCE_SESSION_UPDATED",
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

PREVIOUS_ACTIONS = (
    "ACADEMIC_CLASS_CREATED",
    "ACADEMIC_CLASS_DELETED",
    "ACADEMIC_CLASS_UPDATED",
    "ACADEMIC_TERM_CREATED",
    "ACADEMIC_TERM_DELETED",
    "ACADEMIC_TERM_UPDATED",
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
    "ATTENDANCE_RECORD_UPDATED",
    "ATTENDANCE_SESSION_AMENDED",
    "ATTENDANCE_SESSION_BULK_UPDATED",
    "ATTENDANCE_SESSION_CREATED",
    "ATTENDANCE_SESSION_DELETED",
    "ATTENDANCE_SESSION_SUBMITTED",
    "ATTENDANCE_SESSION_UPDATED",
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


def _replace_action_constraint(actions: tuple[str, ...]) -> None:
    op.execute("ALTER TABLE audit_logs DROP CONSTRAINT IF EXISTS ck_audit_logs_action")
    values = ", ".join(f"'{action}'" for action in actions)
    op.execute(
        "ALTER TABLE audit_logs ADD CONSTRAINT ck_audit_logs_action "
        f"CHECK (action IN ({values}))"
    )


def upgrade() -> None:
    op.execute("ALTER TABLE academic_years DROP CONSTRAINT IF EXISTS ck_academic_years_status")
    op.execute("UPDATE academic_years SET status = 'PLANNED' WHERE status = 'DRAFT'")
    op.execute("UPDATE academic_years SET status = 'ARCHIVED' WHERE status = 'CLOSED'")
    op.execute(
        """
        DO $$
        DECLARE
            offending text;
        BEGIN
            SELECT string_agg(school_id::text, ', ') INTO offending
            FROM (
                SELECT school_id
                FROM academic_years
                WHERE status = 'ACTIVE' AND deleted_at IS NULL
                GROUP BY school_id
                HAVING count(*) > 1
            ) AS duplicated;
            IF offending IS NOT NULL THEN
                RAISE EXCEPTION
                    'Multiple ACTIVE academic years exist for school(s): %. Resolve before migrating.',
                    offending;
            END IF;
        END $$;
        """
    )
    op.execute(
        "ALTER TABLE academic_years ADD CONSTRAINT ck_academic_years_status "
        "CHECK (status IN ('PLANNED', 'ACTIVE', 'CLOSING', 'ARCHIVED'))"
    )
    op.execute("ALTER TABLE academic_years ALTER COLUMN status SET DEFAULT 'PLANNED'")
    op.execute(
        """
        CREATE UNIQUE INDEX uq_academic_years_one_active_per_school
            ON academic_years (school_id)
            WHERE status = 'ACTIVE' AND deleted_at IS NULL
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_academic_years_school_id_status "
        "ON academic_years (school_id, status)"
    )
    _replace_action_constraint(ACTIONS)


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM audit_logs
                WHERE action IN ('ACADEMIC_YEAR_ACTIVATED', 'ACADEMIC_YEAR_ARCHIVED', 'ACADEMIC_YEAR_CLOSING_STARTED')
            ) THEN
                RAISE EXCEPTION
                    'Cannot downgrade: audit_logs contains lifecycle audit actions that the old constraint rejects.';
            END IF;
        END $$;
        """
    )
    _replace_action_constraint(PREVIOUS_ACTIONS)
    op.execute("DROP INDEX IF EXISTS ix_academic_years_school_id_status")
    op.execute("DROP INDEX IF EXISTS uq_academic_years_one_active_per_school")
    op.execute("ALTER TABLE academic_years DROP CONSTRAINT IF EXISTS ck_academic_years_status")
    op.execute(
        "UPDATE academic_years SET status = 'ACTIVE' WHERE status = 'CLOSING'"
    )
    op.execute("UPDATE academic_years SET status = 'CLOSED' WHERE status = 'ARCHIVED'")
    op.execute("UPDATE academic_years SET status = 'DRAFT' WHERE status = 'PLANNED'")
    op.execute(
        "ALTER TABLE academic_years ADD CONSTRAINT ck_academic_years_status "
        "CHECK (status IN ('DRAFT', 'ACTIVE', 'CLOSED'))"
    )
    op.execute("ALTER TABLE academic_years ALTER COLUMN status SET DEFAULT 'DRAFT'")
