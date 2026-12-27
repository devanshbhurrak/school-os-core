"""0036 - HR Management (Phase 6).

Creates:
* departments, designations (school-specific, archivable)
* employees (HR record on top of persons) and effective-dated employee_assignments
* staff_attendance_records and staff_attendance_corrections (separate from student attendance)
* leave_types, leave_policies, leave_applications
* documents entity/document type support for EMPLOYEE + CONTRACT
* RLS school-scoped tenant_isolation policies for every new table
* new audit actions for HR operations
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op
from app.db.rls import drop_policy_sql, school_scoped_policy_sql

revision = "0036_hr_management"
down_revision = "0035_communication"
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
    "IMPORT_JOB_COMPLETED",
    "IMPORT_JOB_CREATED",
    "IMPORT_JOB_FAILED",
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
    "USER_CREATED",
    "USER_DELETED",
    "USER_GRANTED_PLATFORM_ADMIN",
    "USER_REVOKED_PLATFORM_ADMIN",
    "USER_UPDATED",
)

RLS_TABLES = (
    "departments",
    "designations",
    "employees",
    "employee_assignments",
    "staff_attendance_records",
    "staff_attendance_corrections",
    "leave_types",
    "leave_policies",
    "leave_applications",
)


def _replace_action_constraint(actions: tuple[str, ...]) -> None:
    op.execute("ALTER TABLE audit_logs DROP CONSTRAINT IF EXISTS ck_audit_logs_action")
    op.execute("ALTER TABLE audit_logs DROP CONSTRAINT IF EXISTS ck_audit_logs_ck_audit_logs_action")
    values = ", ".join(f"'{action}'" for action in actions)
    op.execute(
        "ALTER TABLE audit_logs ADD CONSTRAINT ck_audit_logs_action "
        f"CHECK (action IN ({values}))"
    )


def _common_columns() -> list[sa.Column]:
    return [
        sa.Column("id", sa.String(26), nullable=False),
        sa.Column("school_id", sa.String(26), nullable=False),
        sa.Column("organization_id", sa.String(26), nullable=False),
        sa.Column("created_by_id", sa.String(26), nullable=True),
        sa.Column("updated_by_id", sa.String(26), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    ]


def upgrade() -> None:
    # --- departments --------------------------------------------------------
    op.create_table(
        "departments",
        *_common_columns(),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="ACTIVE"),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.CheckConstraint("status IN ('ACTIVE', 'ARCHIVED')", name=op.f("ck_departments_status")),
        sa.UniqueConstraint("school_id", "code", name="uq_departments_school_code"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_departments")),
    )
    op.create_index(op.f("ix_departments_school_id"), "departments", ["school_id"])
    op.create_index(op.f("ix_departments_organization_id"), "departments", ["organization_id"])
    op.create_index("ix_departments_school_status", "departments", ["school_id", "status"])

    # --- designations -------------------------------------------------------
    op.create_table(
        "designations",
        *_common_columns(),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="ACTIVE"),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.CheckConstraint("status IN ('ACTIVE', 'ARCHIVED')", name=op.f("ck_designations_status")),
        sa.UniqueConstraint("school_id", "code", name="uq_designations_school_code"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_designations")),
    )
    op.create_index(op.f("ix_designations_school_id"), "designations", ["school_id"])
    op.create_index(op.f("ix_designations_organization_id"), "designations", ["organization_id"])
    op.create_index("ix_designations_school_status", "designations", ["school_id", "status"])

    # --- employees ----------------------------------------------------------
    op.create_table(
        "employees",
        *_common_columns(),
        sa.Column("person_id", sa.String(26), nullable=False),
        sa.Column("employee_code", sa.String(50), nullable=False),
        sa.Column("employment_type", sa.String(24), nullable=False, server_default="FULL_TIME"),
        sa.Column("status", sa.String(24), nullable=False, server_default="ACTIVE"),
        sa.Column("joining_date", sa.Date(), nullable=False),
        sa.Column("employment_start_date", sa.Date(), nullable=False),
        sa.Column("employment_end_date", sa.Date(), nullable=True),
        sa.Column("emergency_contact_name", sa.String(200), nullable=True),
        sa.Column("emergency_contact_phone", sa.String(24), nullable=True),
        sa.Column("emergency_contact_relationship", sa.String(80), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["person_id"], ["persons.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "employment_type IN ('FULL_TIME', 'PART_TIME', 'CONTRACT', 'TEMPORARY', 'VOLUNTEER')",
            name=op.f("ck_employees_employment_type"),
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'ON_LEAVE', 'SUSPENDED', 'RESIGNED', 'TERMINATED', 'RETIRED', 'INACTIVE')",
            name=op.f("ck_employees_status"),
        ),
        sa.CheckConstraint(
            "employment_end_date IS NULL OR employment_end_date >= employment_start_date",
            name=op.f("ck_employees_employment_date_order"),
        ),
        sa.CheckConstraint(
            "employment_end_date IS NULL OR joining_date <= employment_end_date",
            name=op.f("ck_employees_joining_before_end"),
        ),
        sa.UniqueConstraint("school_id", "person_id", name="uq_employees_school_person"),
        sa.UniqueConstraint("school_id", "employee_code", name="uq_employees_school_employee_code"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_employees")),
    )
    op.create_index(op.f("ix_employees_school_id"), "employees", ["school_id"])
    op.create_index(op.f("ix_employees_organization_id"), "employees", ["organization_id"])
    op.create_index(op.f("ix_employees_person_id"), "employees", ["person_id"])
    op.create_index("ix_employees_school_status", "employees", ["school_id", "status"])

    # --- employee_assignments ----------------------------------------------
    op.create_table(
        "employee_assignments",
        *_common_columns(),
        sa.Column("employee_id", sa.String(26), nullable=False),
        sa.Column("department_id", sa.String(26), nullable=True),
        sa.Column("designation_id", sa.String(26), nullable=True),
        sa.Column("reporting_manager_id", sa.String(26), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="ACTIVE"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["department_id"], ["departments.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["designation_id"], ["designations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["reporting_manager_id"], ["employees.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'ENDED')", name=op.f("ck_employee_assignments_status")
        ),
        sa.CheckConstraint(
            "end_date IS NULL OR end_date >= start_date",
            name=op.f("ck_employee_assignments_date_order"),
        ),
        sa.CheckConstraint(
            "reporting_manager_id IS NULL OR reporting_manager_id <> employee_id",
            name=op.f("ck_employee_assignments_manager_not_self"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_employee_assignments")),
    )
    op.create_index(op.f("ix_employee_assignments_school_id"), "employee_assignments", ["school_id"])
    op.create_index(
        op.f("ix_employee_assignments_organization_id"),
        "employee_assignments",
        ["organization_id"],
    )
    op.create_index(
        op.f("ix_employee_assignments_employee_id"), "employee_assignments", ["employee_id"]
    )
    op.create_index(
        op.f("ix_employee_assignments_department_id"), "employee_assignments", ["department_id"]
    )
    op.create_index(
        op.f("ix_employee_assignments_designation_id"),
        "employee_assignments",
        ["designation_id"],
    )
    op.create_index(
        "ix_employee_assignments_employee_start",
        "employee_assignments",
        ["employee_id", "start_date"],
    )
    op.create_index(
        "uq_employee_assignments_one_open_active",
        "employee_assignments",
        ["employee_id"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE' AND end_date IS NULL AND deleted_at IS NULL"),
    )

    # --- staff_attendance_records ------------------------------------------
    op.create_table(
        "staff_attendance_records",
        *_common_columns(),
        sa.Column("employee_id", sa.String(26), nullable=False),
        sa.Column("academic_year_id", sa.String(26), nullable=False),
        sa.Column("attendance_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="PRESENT"),
        sa.Column("check_in_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("check_out_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["academic_year_id"], ["academic_years.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "status IN ('PRESENT', 'ABSENT', 'LATE', 'HALF_DAY', 'ON_LEAVE', 'EXCUSED')",
            name=op.f("ck_staff_attendance_records_status"),
        ),
        sa.CheckConstraint(
            "check_out_at IS NULL OR check_in_at IS NULL OR check_out_at >= check_in_at",
            name=op.f("ck_staff_attendance_check_time_order"),
        ),
        sa.UniqueConstraint(
            "school_id", "employee_id", "attendance_date",
            name="uq_staff_attendance_school_employee_date",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_staff_attendance_records")),
    )
    op.create_index(
        op.f("ix_staff_attendance_records_school_id"),
        "staff_attendance_records",
        ["school_id"],
    )
    op.create_index(
        op.f("ix_staff_attendance_records_organization_id"),
        "staff_attendance_records",
        ["organization_id"],
    )
    op.create_index(
        op.f("ix_staff_attendance_records_employee_id"),
        "staff_attendance_records",
        ["employee_id"],
    )
    op.create_index(
        op.f("ix_staff_attendance_records_academic_year_id"),
        "staff_attendance_records",
        ["academic_year_id"],
    )
    op.create_index(
        "ix_staff_attendance_school_date",
        "staff_attendance_records",
        ["school_id", "attendance_date"],
    )
    op.create_index(
        "ix_staff_attendance_employee_date",
        "staff_attendance_records",
        ["employee_id", "attendance_date"],
    )

    # --- staff_attendance_corrections --------------------------------------
    op.create_table(
        "staff_attendance_corrections",
        *_common_columns(),
        sa.Column("attendance_record_id", sa.String(26), nullable=False),
        sa.Column("requested_status", sa.String(24), nullable=False),
        sa.Column("requested_check_in_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("requested_check_out_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("requested_notes", sa.Text(), nullable=True),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="PENDING"),
        sa.Column("requested_by_user_id", sa.String(26), nullable=True),
        sa.Column("reviewed_by_user_id", sa.String(26), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_note", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["attendance_record_id"], ["staff_attendance_records.id"], ondelete="RESTRICT"
        ),
        sa.CheckConstraint(
            "requested_status IN ('PRESENT', 'ABSENT', 'LATE', 'HALF_DAY', 'ON_LEAVE', 'EXCUSED')",
            name=op.f("ck_staff_attendance_corrections_requested_status"),
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'APPROVED', 'REJECTED')",
            name=op.f("ck_staff_attendance_corrections_status"),
        ),
        sa.CheckConstraint(
            "requested_check_out_at IS NULL OR requested_check_in_at IS NULL "
            "OR requested_check_out_at >= requested_check_in_at",
            name=op.f("ck_staff_attendance_corrections_time_order"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_staff_attendance_corrections")),
    )
    op.create_index(
        op.f("ix_staff_attendance_corrections_school_id"),
        "staff_attendance_corrections",
        ["school_id"],
    )
    op.create_index(
        op.f("ix_staff_attendance_corrections_organization_id"),
        "staff_attendance_corrections",
        ["organization_id"],
    )
    op.create_index(
        op.f("ix_staff_attendance_corrections_attendance_record_id"),
        "staff_attendance_corrections",
        ["attendance_record_id"],
    )
    op.create_index(
        "uq_staff_attendance_corrections_one_pending",
        "staff_attendance_corrections",
        ["attendance_record_id"],
        unique=True,
        postgresql_where=sa.text("status = 'PENDING'"),
    )

    # --- leave_types --------------------------------------------------------
    op.create_table(
        "leave_types",
        *_common_columns(),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("requires_approval", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("allow_half_day", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("status", sa.String(20), nullable=False, server_default="ACTIVE"),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.CheckConstraint("status IN ('ACTIVE', 'ARCHIVED')", name=op.f("ck_leave_types_status")),
        sa.UniqueConstraint("school_id", "code", name="uq_leave_types_school_code"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_leave_types")),
    )
    op.create_index(op.f("ix_leave_types_school_id"), "leave_types", ["school_id"])

    # --- leave_policies -----------------------------------------------------
    op.create_table(
        "leave_policies",
        *_common_columns(),
        sa.Column("leave_type_id", sa.String(26), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("annual_entitlement_days", sa.Numeric(6, 2), nullable=False),
        sa.Column("max_carry_forward_days", sa.Numeric(6, 2), nullable=False, server_default="0"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["leave_type_id"], ["leave_types.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "annual_entitlement_days >= 0",
            name=op.f("ck_leave_policies_entitlement_non_negative"),
        ),
        sa.CheckConstraint(
            "max_carry_forward_days >= 0",
            name=op.f("ck_leave_policies_carry_forward_non_negative"),
        ),
        sa.CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name=op.f("ck_leave_policies_date_order"),
        ),
        sa.UniqueConstraint(
            "school_id", "leave_type_id", "effective_from",
            name="uq_leave_policies_school_type_effective_from",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_leave_policies")),
    )
    op.create_index(op.f("ix_leave_policies_school_id"), "leave_policies", ["school_id"])
    op.create_index(
        op.f("ix_leave_policies_leave_type_id"), "leave_policies", ["leave_type_id"]
    )
    op.create_index(
        "ix_leave_policies_school_type_effective",
        "leave_policies",
        ["school_id", "leave_type_id", "effective_from"],
    )

    # --- leave_applications -------------------------------------------------
    op.create_table(
        "leave_applications",
        *_common_columns(),
        sa.Column("employee_id", sa.String(26), nullable=False),
        sa.Column("leave_type_id", sa.String(26), nullable=False),
        sa.Column("academic_year_id", sa.String(26), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("is_half_day", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("total_days", sa.Numeric(5, 2), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="PENDING"),
        sa.Column("applied_by_user_id", sa.String(26), nullable=True),
        sa.Column("decided_by_user_id", sa.String(26), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_note", sa.Text(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["leave_type_id"], ["leave_types.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["academic_year_id"], ["academic_years.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "status IN ('PENDING', 'APPROVED', 'REJECTED', 'CANCELLED', 'WITHDRAWN')",
            name=op.f("ck_leave_applications_status"),
        ),
        sa.CheckConstraint(
            "end_date >= start_date", name=op.f("ck_leave_applications_date_order")
        ),
        sa.CheckConstraint("total_days > 0", name=op.f("ck_leave_applications_total_positive")),
        sa.CheckConstraint(
            "NOT is_half_day OR (start_date = end_date AND total_days = 0.5)",
            name=op.f("ck_leave_applications_half_day"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_leave_applications")),
    )
    op.create_index(op.f("ix_leave_applications_school_id"), "leave_applications", ["school_id"])
    op.create_index(
        op.f("ix_leave_applications_employee_id"), "leave_applications", ["employee_id"]
    )
    op.create_index(
        op.f("ix_leave_applications_leave_type_id"), "leave_applications", ["leave_type_id"]
    )
    op.create_index(
        op.f("ix_leave_applications_academic_year_id"),
        "leave_applications",
        ["academic_year_id"],
    )
    op.create_index(
        "ix_leave_applications_school_status", "leave_applications", ["school_id", "status"]
    )
    op.create_index(
        "ix_leave_applications_employee_dates",
        "leave_applications",
        ["employee_id", "start_date", "end_date"],
    )

    # --- documents: employee documents -------------------------------------
    op.execute("ALTER TABLE documents DROP CONSTRAINT IF EXISTS ck_documents_entity_type")
    op.execute("ALTER TABLE documents DROP CONSTRAINT IF EXISTS ck_documents_ck_documents_entity_type")
    op.execute(
        "ALTER TABLE documents ADD CONSTRAINT ck_documents_entity_type "
        "CHECK (entity_type IN ('STUDENT', 'TEACHER', 'EMPLOYEE', 'PARENT', 'SCHOOL', 'ANNOUNCEMENT'))"
    )
    op.execute("ALTER TABLE documents DROP CONSTRAINT IF EXISTS ck_documents_document_type")
    op.execute("ALTER TABLE documents DROP CONSTRAINT IF EXISTS ck_documents_ck_documents_document_type")
    op.execute(
        "ALTER TABLE documents ADD CONSTRAINT ck_documents_document_type CHECK (document_type IN ("
        "'PHOTO', 'ID_PROOF', 'BIRTH_CERTIFICATE', 'CERTIFICATE', 'CONTRACT', 'TRANSCRIPT', "
        "'REPORT_CARD', 'ATTACHMENT', 'OTHER'))"
    )

    # --- RLS ----------------------------------------------------------------
    for table in RLS_TABLES:
        for stmt in school_scoped_policy_sql(table, fail_closed=True):
            op.execute(stmt)

    # --- audit actions ------------------------------------------------------
    _replace_action_constraint(ACTIONS)


def downgrade() -> None:
    for table in reversed(RLS_TABLES):
        for stmt in drop_policy_sql(table):
            op.execute(stmt)

    op.drop_table("leave_applications")
    op.drop_table("leave_policies")
    op.drop_table("leave_types")
    op.drop_table("staff_attendance_corrections")
    op.drop_table("staff_attendance_records")
    op.drop_table("employee_assignments")
    op.drop_table("employees")
    op.drop_table("designations")
    op.drop_table("departments")

    # Documents constraints back to 0035 vocabulary.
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
