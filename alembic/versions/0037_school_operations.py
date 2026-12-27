"""0037 - School Operations (Phase 7).

Creates:
* transport_routes, transport_stops, vehicles, transport_route_assignments,
  student_transport_assignments
* library_books, library_copies, library_policies, library_loans,
  library_reservations
* inventory_categories, inventory_locations, inventory_items,
  inventory_stock_movements, assets, asset_assignments, asset_events
* hostels, hostel_rooms, hostel_beds, hostel_allocations
* school-scoped fail-closed RLS policies for every new table
* expanded audit action vocabulary for operations
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op
from app.db.rls import drop_policy_sql, school_scoped_policy_sql

revision = "0037_school_operations"
down_revision = "0036_hr_management"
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

RLS_TABLES = (
    "transport_routes",
    "transport_stops",
    "vehicles",
    "transport_route_assignments",
    "student_transport_assignments",
    "library_books",
    "library_copies",
    "library_policies",
    "library_loans",
    "library_reservations",
    "inventory_categories",
    "inventory_locations",
    "inventory_items",
    "inventory_stock_movements",
    "assets",
    "asset_assignments",
    "asset_events",
    "hostels",
    "hostel_rooms",
    "hostel_beds",
    "hostel_allocations",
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


def _soft_delete_columns() -> list[sa.Column]:
    return [
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    ]


def _version_column() -> sa.Column:
    return sa.Column("version", sa.Integer(), nullable=False, server_default="1")


def _school_org_fks() -> list[sa.ForeignKeyConstraint]:
    return [
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
    ]


def _tenant_indexes(table: str, *, org_index: bool = False) -> None:
    op.create_index(op.f(f"ix_{table}_school_id"), table, ["school_id"])
    if org_index:
        op.create_index(op.f(f"ix_{table}_organization_id"), table, ["organization_id"])


def upgrade() -> None:
    # --- Transport ----------------------------------------------------------
    op.create_table(
        "transport_routes",
        *_common_columns(),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="ACTIVE"),
        *_soft_delete_columns(),
        _version_column(),
        *_school_org_fks(),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'INACTIVE', 'ARCHIVED')",
            name=op.f("ck_transport_routes_status"),
        ),
        sa.UniqueConstraint("school_id", "code", name="uq_transport_routes_school_code"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transport_routes")),
    )
    _tenant_indexes("transport_routes")
    op.create_index("ix_transport_routes_school_status", "transport_routes", ["school_id", "status"])

    op.create_table(
        "transport_stops",
        *_common_columns(),
        sa.Column("route_id", sa.String(26), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("landmark", sa.String(300), nullable=True),
        sa.Column("sequence_no", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="ACTIVE"),
        *_soft_delete_columns(),
        _version_column(),
        *_school_org_fks(),
        sa.ForeignKeyConstraint(["route_id"], ["transport_routes.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'INACTIVE', 'ARCHIVED')",
            name=op.f("ck_transport_stops_status"),
        ),
        sa.CheckConstraint("sequence_no >= 1", name=op.f("ck_transport_stops_sequence_positive")),
        sa.UniqueConstraint("route_id", "sequence_no", name="uq_transport_stops_route_sequence"),
        sa.UniqueConstraint("route_id", "name", name="uq_transport_stops_route_name"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transport_stops")),
    )
    _tenant_indexes("transport_stops")
    op.create_index(op.f("ix_transport_stops_route_id"), "transport_stops", ["route_id"])
    op.create_index("ix_transport_stops_school_route", "transport_stops", ["school_id", "route_id"])

    op.create_table(
        "vehicles",
        *_common_columns(),
        sa.Column("registration_number", sa.String(40), nullable=False),
        sa.Column("make", sa.String(80), nullable=True),
        sa.Column("model", sa.String(80), nullable=True),
        sa.Column("capacity", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="ACTIVE"),
        sa.Column("notes", sa.Text(), nullable=True),
        *_soft_delete_columns(),
        _version_column(),
        *_school_org_fks(),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'MAINTENANCE', 'RETIRED', 'INACTIVE')",
            name=op.f("ck_vehicles_status"),
        ),
        sa.CheckConstraint("capacity > 0", name=op.f("ck_vehicles_capacity_positive")),
        sa.UniqueConstraint(
            "school_id", "registration_number", name="uq_vehicles_school_registration"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_vehicles")),
    )
    _tenant_indexes("vehicles")
    op.create_index("ix_vehicles_school_status", "vehicles", ["school_id", "status"])

    op.create_table(
        "transport_route_assignments",
        *_common_columns(),
        sa.Column("route_id", sa.String(26), nullable=False),
        sa.Column("vehicle_id", sa.String(26), nullable=False),
        sa.Column("driver_employee_id", sa.String(26), nullable=True),
        sa.Column("attendant_employee_id", sa.String(26), nullable=True),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="ACTIVE"),
        sa.Column("notes", sa.Text(), nullable=True),
        _version_column(),
        *_school_org_fks(),
        sa.ForeignKeyConstraint(["route_id"], ["transport_routes.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["vehicle_id"], ["vehicles.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["driver_employee_id"], ["employees.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["attendant_employee_id"], ["employees.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'ENDED', 'CANCELLED')",
            name=op.f("ck_transport_route_assignments_status"),
        ),
        sa.CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name=op.f("ck_transport_route_assignments_date_order"),
        ),
        sa.CheckConstraint(
            "attendant_employee_id IS NULL OR driver_employee_id IS NULL "
            "OR driver_employee_id <> attendant_employee_id",
            name=op.f("ck_transport_route_assignments_distinct_staff"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transport_route_assignments")),
    )
    _tenant_indexes("transport_route_assignments")
    for col in ("route_id", "vehicle_id", "driver_employee_id", "attendant_employee_id"):
        op.create_index(op.f(f"ix_transport_route_assignments_{col}"), "transport_route_assignments", [col])
    op.create_index(
        "ix_transport_route_assignments_school_route",
        "transport_route_assignments",
        ["school_id", "route_id"],
    )
    op.create_index(
        "uq_transport_route_assignments_one_active",
        "transport_route_assignments",
        ["route_id"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )

    op.create_table(
        "student_transport_assignments",
        *_common_columns(),
        sa.Column("student_id", sa.String(26), nullable=False),
        sa.Column("route_id", sa.String(26), nullable=False),
        sa.Column("stop_id", sa.String(26), nullable=True),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="ACTIVE"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("ended_reason", sa.String(300), nullable=True),
        _version_column(),
        *_school_org_fks(),
        sa.ForeignKeyConstraint(["student_id"], ["students.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["route_id"], ["transport_routes.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["stop_id"], ["transport_stops.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'ENDED', 'CANCELLED')",
            name=op.f("ck_student_transport_assignments_status"),
        ),
        sa.CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name=op.f("ck_student_transport_assignments_date_order"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_student_transport_assignments")),
    )
    _tenant_indexes("student_transport_assignments")
    for col in ("student_id", "route_id", "stop_id"):
        op.create_index(op.f(f"ix_student_transport_assignments_{col}"), "student_transport_assignments", [col])
    op.create_index(
        "ix_student_transport_assignments_school_route",
        "student_transport_assignments",
        ["school_id", "route_id"],
    )
    op.create_index(
        "uq_student_transport_assignments_one_active",
        "student_transport_assignments",
        ["student_id"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )

    # --- Library ------------------------------------------------------------
    op.create_table(
        "library_books",
        *_common_columns(),
        sa.Column("isbn", sa.String(20), nullable=True),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("author", sa.String(200), nullable=True),
        sa.Column("publisher", sa.String(200), nullable=True),
        sa.Column("category", sa.String(80), nullable=True),
        sa.Column("edition", sa.String(40), nullable=True),
        sa.Column("language", sa.String(40), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="ACTIVE"),
        *_soft_delete_columns(),
        _version_column(),
        *_school_org_fks(),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'INACTIVE', 'ARCHIVED')",
            name=op.f("ck_library_books_status"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_books")),
    )
    _tenant_indexes("library_books")
    op.create_index("ix_library_books_school_title", "library_books", ["school_id", "title"])
    op.create_index(
        "uq_library_books_school_isbn",
        "library_books",
        ["school_id", "isbn"],
        unique=True,
        postgresql_where=sa.text("isbn IS NOT NULL AND deleted_at IS NULL"),
    )

    op.create_table(
        "library_copies",
        *_common_columns(),
        sa.Column("book_id", sa.String(26), nullable=False),
        sa.Column("copy_code", sa.String(40), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="AVAILABLE"),
        sa.Column("acquired_on", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        *_soft_delete_columns(),
        _version_column(),
        *_school_org_fks(),
        sa.ForeignKeyConstraint(["book_id"], ["library_books.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "status IN ('AVAILABLE', 'UNAVAILABLE', 'LOST', 'DAMAGED', 'RETIRED')",
            name=op.f("ck_library_copies_status"),
        ),
        sa.UniqueConstraint("school_id", "copy_code", name="uq_library_copies_school_code"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_copies")),
    )
    _tenant_indexes("library_copies")
    op.create_index(op.f("ix_library_copies_book_id"), "library_copies", ["book_id"])
    op.create_index(
        "ix_library_copies_school_book_status",
        "library_copies",
        ["school_id", "book_id", "status"],
    )

    op.create_table(
        "library_policies",
        *_common_columns(),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("max_active_loans", sa.Integer(), nullable=False),
        sa.Column("loan_duration_days", sa.Integer(), nullable=False),
        sa.Column("max_renewals", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("renewal_duration_days", sa.Integer(), nullable=False),
        sa.Column("allow_reservations", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("notes", sa.Text(), nullable=True),
        _version_column(),
        *_school_org_fks(),
        sa.CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name=op.f("ck_library_policies_date_order"),
        ),
        sa.CheckConstraint("max_active_loans > 0", name=op.f("ck_library_policies_max_loans_positive")),
        sa.CheckConstraint(
            "loan_duration_days > 0",
            name=op.f("ck_library_policies_loan_duration_positive"),
        ),
        sa.CheckConstraint(
            "max_renewals >= 0",
            name=op.f("ck_library_policies_max_renewals_non_negative"),
        ),
        sa.CheckConstraint(
            "renewal_duration_days > 0",
            name=op.f("ck_library_policies_renewal_duration_positive"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_policies")),
    )
    _tenant_indexes("library_policies")
    op.create_index(
        "ix_library_policies_school_effective",
        "library_policies",
        ["school_id", "effective_from"],
    )

    op.create_table(
        "library_loans",
        *_common_columns(),
        sa.Column("copy_id", sa.String(26), nullable=False),
        sa.Column("borrower_type", sa.String(16), nullable=False),
        sa.Column("borrower_student_id", sa.String(26), nullable=True),
        sa.Column("borrower_employee_id", sa.String(26), nullable=True),
        sa.Column("issued_on", sa.Date(), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=False),
        sa.Column("returned_on", sa.Date(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
        sa.Column("renewal_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("notes", sa.Text(), nullable=True),
        _version_column(),
        *_school_org_fks(),
        sa.ForeignKeyConstraint(["copy_id"], ["library_copies.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["borrower_student_id"], ["students.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["borrower_employee_id"], ["employees.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "borrower_type IN ('STUDENT', 'EMPLOYEE')",
            name=op.f("ck_library_loans_borrower_type"),
        ),
        sa.CheckConstraint("status IN ('ACTIVE', 'RETURNED')", name=op.f("ck_library_loans_status")),
        sa.CheckConstraint("due_on >= issued_on", name=op.f("ck_library_loans_due_after_issue")),
        sa.CheckConstraint(
            "returned_on IS NULL OR returned_on >= issued_on",
            name=op.f("ck_library_loans_return_after_issue"),
        ),
        sa.CheckConstraint(
            "renewal_count >= 0", name=op.f("ck_library_loans_renewal_non_negative")
        ),
        sa.CheckConstraint(
            "(borrower_type = 'STUDENT' AND borrower_student_id IS NOT NULL "
            "AND borrower_employee_id IS NULL) OR "
            "(borrower_type = 'EMPLOYEE' AND borrower_employee_id IS NOT NULL "
            "AND borrower_student_id IS NULL)",
            name=op.f("ck_library_loans_borrower_reference"),
        ),
        sa.CheckConstraint(
            "status <> 'RETURNED' OR returned_on IS NOT NULL",
            name=op.f("ck_library_loans_returned_date_required"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_loans")),
    )
    _tenant_indexes("library_loans")
    for col in ("copy_id", "borrower_student_id", "borrower_employee_id"):
        op.create_index(op.f(f"ix_library_loans_{col}"), "library_loans", [col])
    op.create_index(
        "ix_library_loans_school_status_due", "library_loans", ["school_id", "status", "due_on"]
    )
    op.create_index(
        "uq_library_loans_one_active_per_copy",
        "library_loans",
        ["copy_id"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )

    op.create_table(
        "library_reservations",
        *_common_columns(),
        sa.Column("book_id", sa.String(26), nullable=False),
        sa.Column("borrower_type", sa.String(16), nullable=False),
        sa.Column("borrower_student_id", sa.String(26), nullable=True),
        sa.Column("borrower_employee_id", sa.String(26), nullable=True),
        sa.Column("reserved_on", sa.Date(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="PENDING"),
        sa.Column("notes", sa.Text(), nullable=True),
        _version_column(),
        *_school_org_fks(),
        sa.ForeignKeyConstraint(["book_id"], ["library_books.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["borrower_student_id"], ["students.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["borrower_employee_id"], ["employees.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "borrower_type IN ('STUDENT', 'EMPLOYEE')",
            name=op.f("ck_library_reservations_borrower_type"),
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'FULFILLED', 'CANCELLED', 'EXPIRED')",
            name=op.f("ck_library_reservations_status"),
        ),
        sa.CheckConstraint(
            "(borrower_type = 'STUDENT' AND borrower_student_id IS NOT NULL "
            "AND borrower_employee_id IS NULL) OR "
            "(borrower_type = 'EMPLOYEE' AND borrower_employee_id IS NOT NULL "
            "AND borrower_student_id IS NULL)",
            name=op.f("ck_library_reservations_borrower_reference"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_reservations")),
    )
    _tenant_indexes("library_reservations")
    for col in ("book_id", "borrower_student_id", "borrower_employee_id"):
        op.create_index(op.f(f"ix_library_reservations_{col}"), "library_reservations", [col])
    op.create_index(
        "ix_library_reservations_school_status",
        "library_reservations",
        ["school_id", "status"],
    )
    op.create_index(
        "uq_library_reservations_pending_student",
        "library_reservations",
        ["book_id", "borrower_student_id"],
        unique=True,
        postgresql_where=sa.text("status = 'PENDING' AND borrower_student_id IS NOT NULL"),
    )
    op.create_index(
        "uq_library_reservations_pending_employee",
        "library_reservations",
        ["book_id", "borrower_employee_id"],
        unique=True,
        postgresql_where=sa.text("status = 'PENDING' AND borrower_employee_id IS NOT NULL"),
    )

    # --- Inventory and assets ----------------------------------------------
    op.create_table(
        "inventory_categories",
        *_common_columns(),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="ACTIVE"),
        *_soft_delete_columns(),
        _version_column(),
        *_school_org_fks(),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'INACTIVE', 'ARCHIVED')",
            name=op.f("ck_inventory_categories_status"),
        ),
        sa.UniqueConstraint("school_id", "code", name="uq_inventory_categories_school_code"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inventory_categories")),
    )
    _tenant_indexes("inventory_categories")

    op.create_table(
        "inventory_locations",
        *_common_columns(),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="ACTIVE"),
        *_soft_delete_columns(),
        _version_column(),
        *_school_org_fks(),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'INACTIVE', 'ARCHIVED')",
            name=op.f("ck_inventory_locations_status"),
        ),
        sa.UniqueConstraint("school_id", "code", name="uq_inventory_locations_school_code"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inventory_locations")),
    )
    _tenant_indexes("inventory_locations")

    op.create_table(
        "inventory_items",
        *_common_columns(),
        sa.Column("category_id", sa.String(26), nullable=True),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("unit", sa.String(30), nullable=False),
        sa.Column("minimum_stock", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="ACTIVE"),
        *_soft_delete_columns(),
        _version_column(),
        *_school_org_fks(),
        sa.ForeignKeyConstraint(["category_id"], ["inventory_categories.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'INACTIVE', 'ARCHIVED')",
            name=op.f("ck_inventory_items_status"),
        ),
        sa.CheckConstraint(
            "minimum_stock >= 0", name=op.f("ck_inventory_items_min_stock_non_negative")
        ),
        sa.UniqueConstraint("school_id", "code", name="uq_inventory_items_school_code"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inventory_items")),
    )
    _tenant_indexes("inventory_items")
    op.create_index(op.f("ix_inventory_items_category_id"), "inventory_items", ["category_id"])
    op.create_index("ix_inventory_items_school_status", "inventory_items", ["school_id", "status"])

    op.create_table(
        "inventory_stock_movements",
        *_common_columns(),
        sa.Column("item_id", sa.String(26), nullable=False),
        sa.Column("location_id", sa.String(26), nullable=False),
        sa.Column("movement_type", sa.String(20), nullable=False),
        sa.Column("direction", sa.String(4), nullable=False),
        sa.Column("quantity", sa.Numeric(12, 2), nullable=False),
        sa.Column("occurred_on", sa.Date(), nullable=False),
        sa.Column("reference", sa.String(120), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("idempotency_key", sa.String(100), nullable=True),
        sa.Column("transfer_group_id", sa.String(26), nullable=True),
        *_school_org_fks(),
        sa.ForeignKeyConstraint(["item_id"], ["inventory_items.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["location_id"], ["inventory_locations.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "movement_type IN ('OPENING', 'RECEIPT', 'ISSUE', 'RETURN', 'ADJUSTMENT', "
            "'TRANSFER', 'DAMAGE', 'LOSS', 'WRITE_OFF')",
            name=op.f("ck_inventory_stock_movements_type"),
        ),
        sa.CheckConstraint(
            "direction IN ('IN', 'OUT')",
            name=op.f("ck_inventory_stock_movements_direction"),
        ),
        sa.CheckConstraint(
            "quantity > 0", name=op.f("ck_inventory_stock_movements_quantity_positive")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inventory_stock_movements")),
    )
    _tenant_indexes("inventory_stock_movements")
    op.create_index(op.f("ix_inventory_stock_movements_item_id"), "inventory_stock_movements", ["item_id"])
    op.create_index(
        op.f("ix_inventory_stock_movements_location_id"),
        "inventory_stock_movements",
        ["location_id"],
    )
    op.create_index(
        op.f("ix_inventory_stock_movements_transfer_group_id"),
        "inventory_stock_movements",
        ["transfer_group_id"],
    )
    op.create_index(
        "ix_inventory_stock_movements_item_location",
        "inventory_stock_movements",
        ["item_id", "location_id"],
    )
    op.create_index(
        "ix_inventory_stock_movements_school_date",
        "inventory_stock_movements",
        ["school_id", "occurred_on"],
    )
    op.create_index(
        "uq_inventory_stock_movements_idempotency",
        "inventory_stock_movements",
        ["school_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )

    op.create_table(
        "assets",
        *_common_columns(),
        sa.Column("category_id", sa.String(26), nullable=True),
        sa.Column("asset_code", sa.String(50), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("serial_number", sa.String(100), nullable=True),
        sa.Column("condition", sa.String(20), nullable=False, server_default="NEW"),
        sa.Column("status", sa.String(24), nullable=False, server_default="ACTIVE"),
        sa.Column("acquired_on", sa.Date(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        *_soft_delete_columns(),
        _version_column(),
        *_school_org_fks(),
        sa.ForeignKeyConstraint(["category_id"], ["inventory_categories.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "condition IN ('NEW', 'GOOD', 'FAIR', 'POOR', 'DAMAGED')",
            name=op.f("ck_assets_condition"),
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'IN_MAINTENANCE', 'RETIRED', 'DISPOSED', 'LOST')",
            name=op.f("ck_assets_status"),
        ),
        sa.UniqueConstraint("school_id", "asset_code", name="uq_assets_school_code"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_assets")),
    )
    _tenant_indexes("assets")
    op.create_index(op.f("ix_assets_category_id"), "assets", ["category_id"])
    op.create_index("ix_assets_school_status", "assets", ["school_id", "status"])

    op.create_table(
        "asset_assignments",
        *_common_columns(),
        sa.Column("asset_id", sa.String(26), nullable=False),
        sa.Column("assigned_to_employee_id", sa.String(26), nullable=True),
        sa.Column("location_id", sa.String(26), nullable=True),
        sa.Column("assigned_from", sa.Date(), nullable=False),
        sa.Column("assigned_to", sa.Date(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
        sa.Column("notes", sa.Text(), nullable=True),
        _version_column(),
        *_school_org_fks(),
        sa.ForeignKeyConstraint(["asset_id"], ["assets.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["assigned_to_employee_id"], ["employees.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["location_id"], ["inventory_locations.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'ENDED')", name=op.f("ck_asset_assignments_status")
        ),
        sa.CheckConstraint(
            "assigned_to IS NULL OR assigned_to >= assigned_from",
            name=op.f("ck_asset_assignments_date_order"),
        ),
        sa.CheckConstraint(
            "(assigned_to_employee_id IS NOT NULL AND location_id IS NULL) OR "
            "(assigned_to_employee_id IS NULL AND location_id IS NOT NULL)",
            name=op.f("ck_asset_assignments_target"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_asset_assignments")),
    )
    _tenant_indexes("asset_assignments")
    for col in ("asset_id", "assigned_to_employee_id", "location_id"):
        op.create_index(op.f(f"ix_asset_assignments_{col}"), "asset_assignments", [col])
    op.create_index(
        "ix_asset_assignments_school_asset", "asset_assignments", ["school_id", "asset_id"]
    )
    op.create_index(
        "uq_asset_assignments_one_active",
        "asset_assignments",
        ["asset_id"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )

    op.create_table(
        "asset_events",
        *_common_columns(),
        sa.Column("asset_id", sa.String(26), nullable=False),
        sa.Column("event_type", sa.String(24), nullable=False),
        sa.Column("event_date", sa.Date(), nullable=False),
        sa.Column("from_location_id", sa.String(26), nullable=True),
        sa.Column("to_location_id", sa.String(26), nullable=True),
        sa.Column("condition_from", sa.String(20), nullable=True),
        sa.Column("condition_to", sa.String(20), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        *_school_org_fks(),
        sa.ForeignKeyConstraint(["asset_id"], ["assets.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["from_location_id"], ["inventory_locations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["to_location_id"], ["inventory_locations.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "event_type IN ('MAINTENANCE', 'CONDITION_CHANGE', 'LOCATION_TRANSFER', "
            "'RETIRED', 'DISPOSED', 'LOST')",
            name=op.f("ck_asset_events_type"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_asset_events")),
    )
    _tenant_indexes("asset_events")
    op.create_index(op.f("ix_asset_events_asset_id"), "asset_events", ["asset_id"])
    op.create_index("ix_asset_events_school_asset", "asset_events", ["school_id", "asset_id"])

    # --- Hostel -------------------------------------------------------------
    op.create_table(
        "hostels",
        *_common_columns(),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("gender_policy", sa.String(16), nullable=True),
        sa.Column("warden_employee_id", sa.String(26), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="ACTIVE"),
        *_soft_delete_columns(),
        _version_column(),
        *_school_org_fks(),
        sa.ForeignKeyConstraint(["warden_employee_id"], ["employees.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'INACTIVE', 'ARCHIVED')", name=op.f("ck_hostels_status")
        ),
        sa.UniqueConstraint("school_id", "code", name="uq_hostels_school_code"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hostels")),
    )
    _tenant_indexes("hostels")
    op.create_index(
        op.f("ix_hostels_warden_employee_id"), "hostels", ["warden_employee_id"]
    )
    op.create_index("ix_hostels_school_status", "hostels", ["school_id", "status"])

    op.create_table(
        "hostel_rooms",
        *_common_columns(),
        sa.Column("hostel_id", sa.String(26), nullable=False),
        sa.Column("building_name", sa.String(120), nullable=True),
        sa.Column("floor", sa.Integer(), nullable=True),
        sa.Column("room_number", sa.String(40), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="ACTIVE"),
        *_soft_delete_columns(),
        _version_column(),
        *_school_org_fks(),
        sa.ForeignKeyConstraint(["hostel_id"], ["hostels.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'INACTIVE', 'ARCHIVED')",
            name=op.f("ck_hostel_rooms_status"),
        ),
        sa.UniqueConstraint("hostel_id", "room_number", name="uq_hostel_rooms_hostel_number"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hostel_rooms")),
    )
    _tenant_indexes("hostel_rooms")
    op.create_index(op.f("ix_hostel_rooms_hostel_id"), "hostel_rooms", ["hostel_id"])
    op.create_index("ix_hostel_rooms_school_hostel", "hostel_rooms", ["school_id", "hostel_id"])

    op.create_table(
        "hostel_beds",
        *_common_columns(),
        sa.Column("room_id", sa.String(26), nullable=False),
        sa.Column("bed_code", sa.String(40), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="ACTIVE"),
        *_soft_delete_columns(),
        _version_column(),
        *_school_org_fks(),
        sa.ForeignKeyConstraint(["room_id"], ["hostel_rooms.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'INACTIVE', 'MAINTENANCE')",
            name=op.f("ck_hostel_beds_status"),
        ),
        sa.UniqueConstraint("room_id", "bed_code", name="uq_hostel_beds_room_code"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hostel_beds")),
    )
    _tenant_indexes("hostel_beds")
    op.create_index(op.f("ix_hostel_beds_room_id"), "hostel_beds", ["room_id"])
    op.create_index("ix_hostel_beds_school_room", "hostel_beds", ["school_id", "room_id"])

    op.create_table(
        "hostel_allocations",
        *_common_columns(),
        sa.Column("student_id", sa.String(26), nullable=False),
        sa.Column("bed_id", sa.String(26), nullable=False),
        sa.Column("allocated_from", sa.Date(), nullable=False),
        sa.Column("allocated_to", sa.Date(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
        sa.Column("notes", sa.Text(), nullable=True),
        _version_column(),
        *_school_org_fks(),
        sa.ForeignKeyConstraint(["student_id"], ["students.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["bed_id"], ["hostel_beds.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'ENDED')", name=op.f("ck_hostel_allocations_status")
        ),
        sa.CheckConstraint(
            "allocated_to IS NULL OR allocated_to >= allocated_from",
            name=op.f("ck_hostel_allocations_date_order"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hostel_allocations")),
    )
    _tenant_indexes("hostel_allocations")
    for col in ("student_id", "bed_id"):
        op.create_index(op.f(f"ix_hostel_allocations_{col}"), "hostel_allocations", [col])
    op.create_index(
        "ix_hostel_allocations_school_student",
        "hostel_allocations",
        ["school_id", "student_id"],
    )
    op.create_index(
        "uq_hostel_allocations_one_active_bed",
        "hostel_allocations",
        ["bed_id"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )
    op.create_index(
        "uq_hostel_allocations_one_active_student",
        "hostel_allocations",
        ["student_id"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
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

    op.drop_table("hostel_allocations")
    op.drop_table("hostel_beds")
    op.drop_table("hostel_rooms")
    op.drop_table("hostels")
    op.drop_table("asset_events")
    op.drop_table("asset_assignments")
    op.drop_table("assets")
    op.drop_table("inventory_stock_movements")
    op.drop_table("inventory_items")
    op.drop_table("inventory_locations")
    op.drop_table("inventory_categories")
    op.drop_table("library_reservations")
    op.drop_table("library_loans")
    op.drop_table("library_policies")
    op.drop_table("library_copies")
    op.drop_table("library_books")
    op.drop_table("student_transport_assignments")
    op.drop_table("transport_route_assignments")
    op.drop_table("vehicles")
    op.drop_table("transport_stops")
    op.drop_table("transport_routes")

    # Keep the expanded audit-action constraint on downgrade: old audit rows may
    # already reference the operations actions, and dropping them loses history.
