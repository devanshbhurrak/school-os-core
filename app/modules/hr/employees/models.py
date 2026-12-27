"""HR employee, department, designation and assignment models."""
from __future__ import annotations

from datetime import date

from sqlalchemy import (
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.mixins import ActorMixin, PKMixin, SoftDeleteMixin, TimestampMixin, VersionMixin
from app.db.types import ULIDType, enum_check
from app.modules.hr.enums import (
    EmployeeAssignmentStatus,
    EmployeeStatus,
    EmploymentType,
    EntityStatus,
)


class Department(PKMixin, TimestampMixin, VersionMixin, SoftDeleteMixin, ActorMixin, Base):
    """School-specific department. Never hard-coded."""

    __tablename__ = "departments"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=EntityStatus.ACTIVE.value,
        server_default=EntityStatus.ACTIVE.value,
    )

    __table_args__ = (
        enum_check("status", EntityStatus, "ck_departments_status"),
        UniqueConstraint("school_id", "code", name="uq_departments_school_code"),
        Index("ix_departments_school_status", "school_id", "status"),
    )


class Designation(PKMixin, TimestampMixin, VersionMixin, SoftDeleteMixin, ActorMixin, Base):
    """School-specific designation. Never hard-coded."""

    __tablename__ = "designations"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=EntityStatus.ACTIVE.value,
        server_default=EntityStatus.ACTIVE.value,
    )

    __table_args__ = (
        enum_check("status", EntityStatus, "ck_designations_status"),
        UniqueConstraint("school_id", "code", name="uq_designations_school_code"),
        Index("ix_designations_school_status", "school_id", "status"),
    )


class Employee(PKMixin, TimestampMixin, VersionMixin, SoftDeleteMixin, ActorMixin, Base):
    """The HR record for a person at one school.

    A person is not necessarily a user and a user is not necessarily an
    employee. Employee identity reuses `persons`; no login account is created
    here. Current department/designation/manager are derived from the
    effective-dated `employee_assignments` history, not duplicated here.
    """

    __tablename__ = "employees"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    person_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("persons.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    employee_code: Mapped[str] = mapped_column(String(50), nullable=False)
    employment_type: Mapped[str] = mapped_column(
        String(24), nullable=False, default=EmploymentType.FULL_TIME.value,
        server_default=EmploymentType.FULL_TIME.value,
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=EmployeeStatus.ACTIVE.value,
        server_default=EmployeeStatus.ACTIVE.value,
    )
    joining_date: Mapped[date] = mapped_column(Date, nullable=False)
    employment_start_date: Mapped[date] = mapped_column(Date, nullable=False)
    employment_end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Emergency contact is sensitive HR information; returned only with
    # hr.employee.sensitive_read.
    emergency_contact_name: Mapped[str | None] = mapped_column(String(200))
    emergency_contact_phone: Mapped[str | None] = mapped_column(String(24))
    emergency_contact_relationship: Mapped[str | None] = mapped_column(String(80))
    notes: Mapped[str | None] = mapped_column(Text)

    person = relationship("Person", foreign_keys=[person_id], lazy="raise")

    __table_args__ = (
        enum_check("employment_type", EmploymentType, "ck_employees_employment_type"),
        enum_check("status", EmployeeStatus, "ck_employees_status"),
        CheckConstraint(
            "employment_end_date IS NULL OR employment_end_date >= employment_start_date",
            name="ck_employees_employment_date_order",
        ),
        CheckConstraint(
            "employment_end_date IS NULL OR joining_date <= employment_end_date",
            name="ck_employees_joining_before_end",
        ),
        UniqueConstraint("school_id", "person_id", name="uq_employees_school_person"),
        UniqueConstraint("school_id", "employee_code", name="uq_employees_school_employee_code"),
        Index("ix_employees_school_status", "school_id", "status"),
    )


class EmployeeAssignment(
    PKMixin, TimestampMixin, VersionMixin, SoftDeleteMixin, ActorMixin, Base
):
    """Effective-dated employment assignment (department/designation/manager).

    History is append/end only. Creating a new assignment never overwrites an
    old one; overlapping active assignments are rejected by the service under
    a per-employee advisory lock and by the partial unique index that allows at
    most one open-ended ACTIVE assignment per employee.
    """

    __tablename__ = "employee_assignments"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    employee_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("employees.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    department_id: Mapped[str | None] = mapped_column(
        ULIDType, ForeignKey("departments.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    designation_id: Mapped[str | None] = mapped_column(
        ULIDType, ForeignKey("designations.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    reporting_manager_id: Mapped[str | None] = mapped_column(
        ULIDType, ForeignKey("employees.id", ondelete="RESTRICT"), nullable=True
    )
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=EmployeeAssignmentStatus.ACTIVE.value,
        server_default=EmployeeAssignmentStatus.ACTIVE.value,
    )
    notes: Mapped[str | None] = mapped_column(Text)

    department = relationship("Department", foreign_keys=[department_id], lazy="raise")
    designation = relationship("Designation", foreign_keys=[designation_id], lazy="raise")

    __table_args__ = (
        enum_check("status", EmployeeAssignmentStatus, "ck_employee_assignments_status"),
        CheckConstraint(
            "end_date IS NULL OR end_date >= start_date",
            name="ck_employee_assignments_date_order",
        ),
        CheckConstraint(
            "reporting_manager_id IS NULL OR reporting_manager_id <> employee_id",
            name="ck_employee_assignments_manager_not_self",
        ),
        Index(
            "ix_employee_assignments_employee_start",
            "employee_id",
            "start_date",
        ),
        Index(
            "uq_employee_assignments_one_open_active",
            "employee_id",
            unique=True,
            postgresql_where=text(
                "status = 'ACTIVE' AND end_date IS NULL AND deleted_at IS NULL"
            ),
        ),
    )
