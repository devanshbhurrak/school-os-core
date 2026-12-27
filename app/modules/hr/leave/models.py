"""Leave management models — types, effective-dated policies, applications."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.mixins import ActorMixin, PKMixin, SoftDeleteMixin, TimestampMixin, VersionMixin
from app.db.types import ULIDType, enum_check
from app.modules.hr.enums import EntityStatus, LeaveApplicationStatus


class LeaveType(PKMixin, TimestampMixin, VersionMixin, SoftDeleteMixin, ActorMixin, Base):
    """School-specific leave type (e.g. Casual, Sick, Earned)."""

    __tablename__ = "leave_types"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500))
    requires_approval: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    allow_half_day: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=EntityStatus.ACTIVE.value,
        server_default=EntityStatus.ACTIVE.value,
    )

    __table_args__ = (
        enum_check("status", EntityStatus, "ck_leave_types_status"),
        UniqueConstraint("school_id", "code", name="uq_leave_types_school_code"),
    )


class LeavePolicy(PKMixin, TimestampMixin, VersionMixin, SoftDeleteMixin, ActorMixin, Base):
    """Effective-dated entitlement policy for a leave type.

    Policies are effective-dated rows. Changes create a new effective-dated
    row rather than changing historical entitlement truth.
    """

    __tablename__ = "leave_policies"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    leave_type_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("leave_types.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    annual_entitlement_days: Mapped[Decimal] = mapped_column(
        Numeric(6, 2), nullable=False
    )
    max_carry_forward_days: Mapped[Decimal] = mapped_column(
        Numeric(6, 2), nullable=False, server_default=text("0")
    )
    notes: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint(
            "annual_entitlement_days >= 0",
            name="ck_leave_policies_entitlement_non_negative",
        ),
        CheckConstraint(
            "max_carry_forward_days >= 0",
            name="ck_leave_policies_carry_forward_non_negative",
        ),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="ck_leave_policies_date_order",
        ),
        UniqueConstraint(
            "school_id", "leave_type_id", "effective_from",
            name="uq_leave_policies_school_type_effective_from",
        ),
        Index(
            "ix_leave_policies_school_type_effective",
            "school_id",
            "leave_type_id",
            "effective_from",
        ),
    )


class LeaveApplication(
    PKMixin, TimestampMixin, VersionMixin, SoftDeleteMixin, ActorMixin, Base
):
    """An employee leave application and its approval state."""

    __tablename__ = "leave_applications"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    employee_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("employees.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    leave_type_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("leave_types.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    academic_year_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("academic_years.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    is_half_day: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    total_days: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=LeaveApplicationStatus.PENDING.value,
        server_default=LeaveApplicationStatus.PENDING.value,
    )
    applied_by_user_id: Mapped[str | None] = mapped_column(ULIDType, nullable=True)
    decided_by_user_id: Mapped[str | None] = mapped_column(ULIDType, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_note: Mapped[str | None] = mapped_column(Text)

    employee = relationship("Employee", foreign_keys=[employee_id], lazy="raise")
    leave_type = relationship("LeaveType", foreign_keys=[leave_type_id], lazy="raise")

    __table_args__ = (
        enum_check("status", LeaveApplicationStatus, "ck_leave_applications_status"),
        CheckConstraint(
            "end_date >= start_date", name="ck_leave_applications_date_order"
        ),
        CheckConstraint(
            "total_days > 0", name="ck_leave_applications_total_positive"
        ),
        CheckConstraint(
            "NOT is_half_day OR (start_date = end_date AND total_days = 0.5)",
            name="ck_leave_applications_half_day",
        ),
        Index(
            "ix_leave_applications_school_status", "school_id", "status"
        ),
        Index(
            "ix_leave_applications_employee_dates",
            "employee_id",
            "start_date",
            "end_date",
        ),
    )
