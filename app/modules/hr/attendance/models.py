"""Staff attendance models — separate from student attendance."""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import ActorMixin, PKMixin, TimestampMixin, VersionMixin
from app.db.types import ULIDType, enum_check
from app.modules.hr.enums import (
    StaffAttendanceCorrectionStatus,
    StaffAttendanceStatus,
)


class StaffAttendanceRecord(PKMixin, TimestampMixin, VersionMixin, ActorMixin, Base):
    """One staff attendance mark per employee per school date."""

    __tablename__ = "staff_attendance_records"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    employee_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("employees.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    academic_year_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("academic_years.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    attendance_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=StaffAttendanceStatus.PRESENT.value,
        server_default=StaffAttendanceStatus.PRESENT.value,
    )
    check_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    check_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        UniqueConstraint(
            "school_id", "employee_id", "attendance_date",
            name="uq_staff_attendance_school_employee_date",
        ),
        enum_check("status", StaffAttendanceStatus, "ck_staff_attendance_records_status"),
        CheckConstraint(
            "check_out_at IS NULL OR check_in_at IS NULL OR check_out_at >= check_in_at",
            name="ck_staff_attendance_check_time_order",
        ),
        Index(
            "ix_staff_attendance_school_date",
            "school_id",
            "attendance_date",
        ),
        Index(
            "ix_staff_attendance_employee_date",
            "employee_id",
            "attendance_date",
        ),
    )


class StaffAttendanceCorrection(
    PKMixin, TimestampMixin, VersionMixin, ActorMixin, Base
):
    """A request to correct a staff attendance record, with approval workflow."""

    __tablename__ = "staff_attendance_corrections"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    attendance_record_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("staff_attendance_records.id", ondelete="RESTRICT"),
        nullable=False, index=True,
    )
    requested_status: Mapped[str] = mapped_column(String(24), nullable=False)
    requested_check_in_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    requested_check_out_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    requested_notes: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False,
        default=StaffAttendanceCorrectionStatus.PENDING.value,
        server_default=StaffAttendanceCorrectionStatus.PENDING.value,
    )
    requested_by_user_id: Mapped[str | None] = mapped_column(ULIDType, nullable=True)
    reviewed_by_user_id: Mapped[str | None] = mapped_column(ULIDType, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_note: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        enum_check(
            "requested_status", StaffAttendanceStatus,
            "ck_staff_attendance_corrections_requested_status",
        ),
        enum_check(
            "status", StaffAttendanceCorrectionStatus,
            "ck_staff_attendance_corrections_status",
        ),
        CheckConstraint(
            "requested_check_out_at IS NULL OR requested_check_in_at IS NULL "
            "OR requested_check_out_at >= requested_check_in_at",
            name="ck_staff_attendance_corrections_time_order",
        ),
        Index(
            "uq_staff_attendance_corrections_one_pending",
            "attendance_record_id",
            unique=True,
            postgresql_where=text("status = 'PENDING'"),
        ),
    )
