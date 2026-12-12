"""Add promoted_from_enrollment_id to student_enrollments.

Promotion lineage: when a student is promoted from one academic year to the
next, the new enrollment references its source enrollment through this column.
This preserves academic history and enables provenance queries.

A partial unique index enforces one ACTIVE enrollment per student per
academic year (shared with the existing enrollment service constraint).
"""

import sqlalchemy as sa

from alembic import op
from app.db.types import ULIDType

revision = "0027_promotion_lineage"
down_revision = "0026_assignment_conflict_indexes"


def upgrade() -> None:
    op.add_column(
        "student_enrollments",
        sa.Column("promoted_from_enrollment_id", ULIDType, nullable=True, index=True),
    )
    op.create_foreign_key(
        "fk_student_enrollments_promoted_from",
        "student_enrollments",
        "student_enrollments",
        ["promoted_from_enrollment_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    # Partial unique index: one ACTIVE enrollment per student per year.
    # Matches the constraint referenced by the existing enrollment service
    # race-proofing code (uq_enrollment_student_year_active).
    op.execute(
        sa.text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_enrollment_student_year_active
            ON student_enrollments (student_id, academic_year_id)
            WHERE status = 'ACTIVE'
            """
        )
    )
    # Add ENROLLMENT_PROMOTED to audit_logs action check constraint
    op.execute(
        sa.text(
            "ALTER TABLE audit_logs DROP CONSTRAINT IF EXISTS ck_audit_logs_action"
        )
    )
    op.execute(
        sa.text(
            """
            ALTER TABLE audit_logs ADD CONSTRAINT ck_audit_logs_action CHECK (action::text = ANY (ARRAY[
                'ORGANIZATION_CREATED'::character varying, 'ORGANIZATION_UPDATED'::character varying, 'ORGANIZATION_DELETED'::character varying,
                'SCHOOL_CREATED'::character varying, 'SCHOOL_UPDATED'::character varying, 'SCHOOL_DELETED'::character varying,
                'USER_CREATED'::character varying, 'USER_UPDATED'::character varying, 'USER_DELETED'::character varying,
                'MEMBERSHIP_CREATED'::character varying, 'MEMBERSHIP_UPDATED'::character varying, 'MEMBERSHIP_ENDED'::character varying,
                'ROLE_CREATED'::character varying, 'ROLE_UPDATED'::character varying, 'ROLE_DELETED'::character varying, 'ROLE_GRANTED'::character varying, 'ROLE_REVOKED'::character varying,
                'PERSON_CREATED'::character varying, 'PERSON_UPDATED'::character varying, 'PERSON_DELETED'::character varying, 'PERSON_MERGED'::character varying,
                'ADDRESS_CREATED'::character varying, 'ADDRESS_UPDATED'::character varying, 'ADDRESS_DELETED'::character varying,
                'CONTACT_CREATED'::character varying, 'CONTACT_UPDATED'::character varying, 'CONTACT_DELETED'::character varying,
                'LOGIN_SUCCESS'::character varying, 'LOGOUT'::character varying, 'PASSWORD_CHANGED'::character varying, 'PASSWORD_RESET_REQUESTED'::character varying, 'PASSWORD_RESET_CONFIRMED'::character varying,
                'ACADEMIC_YEAR_CREATED'::character varying, 'ACADEMIC_YEAR_UPDATED'::character varying, 'ACADEMIC_YEAR_DELETED'::character varying,
                'ACADEMIC_TERM_CREATED'::character varying, 'ACADEMIC_TERM_UPDATED'::character varying, 'ACADEMIC_TERM_DELETED'::character varying,
                'ACADEMIC_CLASS_CREATED'::character varying, 'ACADEMIC_CLASS_UPDATED'::character varying, 'ACADEMIC_CLASS_DELETED'::character varying,
                'SUBJECT_CREATED'::character varying, 'SUBJECT_UPDATED'::character varying, 'SUBJECT_DELETED'::character varying,
                'CLASS_SUBJECT_CREATED'::character varying, 'CLASS_SUBJECT_DELETED'::character varying,
                'COHORT_CREATED'::character varying, 'COHORT_UPDATED'::character varying, 'COHORT_DELETED'::character varying,
                'STUDENT_CREATED'::character varying, 'STUDENT_UPDATED'::character varying, 'STUDENT_DELETED'::character varying,
                'STUDENT_GUARDIAN_CREATED'::character varying, 'STUDENT_GUARDIAN_UPDATED'::character varying, 'STUDENT_GUARDIAN_DELETED'::character varying,
                'TEACHER_CREATED'::character varying, 'TEACHER_UPDATED'::character varying, 'TEACHER_DELETED'::character varying,
                'TEACHER_ASSIGNED'::character varying, 'TEACHER_ASSIGNMENT_UPDATED'::character varying, 'TEACHER_ASSIGNMENT_ENDED'::character varying,
                'PERIOD_DEFINITION_CREATED'::character varying, 'PERIOD_DEFINITION_UPDATED'::character varying, 'PERIOD_DEFINITION_DELETED'::character varying,
                'TIMETABLE_SLOT_CREATED'::character varying, 'TIMETABLE_SLOT_UPDATED'::character varying, 'TIMETABLE_SLOT_CANCELLED'::character varying,
                'ANNOUNCEMENT_CREATED'::character varying, 'ANNOUNCEMENT_UPDATED'::character varying, 'ANNOUNCEMENT_DELETED'::character varying,
                'ANNOUNCEMENT_PUBLISHED'::character varying, 'ANNOUNCEMENT_ARCHIVED'::character varying,
                'ATTENDANCE_SESSION_CREATED'::character varying, 'ATTENDANCE_SESSION_UPDATED'::character varying, 'ATTENDANCE_SESSION_DELETED'::character varying,
                'ATTENDANCE_SESSION_SUBMITTED'::character varying, 'ATTENDANCE_SESSION_AMENDED'::character varying, 'ATTENDANCE_SESSION_BULK_UPDATED'::character varying,
                'ATTENDANCE_RECORD_UPDATED'::character varying,
                'ENROLLMENT_CREATED'::character varying, 'ENROLLMENT_UPDATED'::character varying, 'ENROLLMENT_DELETED'::character varying,
                'IMPORT_JOB_CREATED'::character varying, 'IMPORT_JOB_COMPLETED'::character varying, 'IMPORT_JOB_FAILED'::character varying,
                'REPORT_EXPORTED'::character varying,
                'PARENT_CREATED'::character varying, 'PARENT_UPDATED'::character varying, 'PARENT_DELETED'::character varying,
                'STUDENT_PARENT_LINKED'::character varying, 'STUDENT_PARENT_UNLINKED'::character varying,
                'ENROLLMENT_PROMOTED'::character varying
            ]))
            """
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "DROP INDEX IF EXISTS uq_enrollment_student_year_active"
        )
    )
    op.drop_constraint(
        "fk_student_enrollments_promoted_from", "student_enrollments", type_="foreignkey"
    )
    op.drop_index("ix_student_enrollments_promoted_from_enrollment_id")
    op.drop_column("student_enrollments", "promoted_from_enrollment_id")
