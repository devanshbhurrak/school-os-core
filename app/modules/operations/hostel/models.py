"""Hostel models: hostels, rooms, beds and effective-dated student allocations."""
from __future__ import annotations

from datetime import date

from sqlalchemy import (
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import ActorMixin, PKMixin, SoftDeleteMixin, TimestampMixin, VersionMixin
from app.db.types import ULIDType, enum_check
from app.modules.operations.enums import (
    AllocationStatus,
    BedStatus,
    EntityStatus,
)


class Hostel(
    PKMixin, TimestampMixin, VersionMixin, SoftDeleteMixin, ActorMixin, Base
):
    __tablename__ = "hostels"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500))
    gender_policy: Mapped[str | None] = mapped_column(String(16))
    warden_employee_id: Mapped[str | None] = mapped_column(
        ULIDType, ForeignKey("employees.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=EntityStatus.ACTIVE.value,
        server_default=EntityStatus.ACTIVE.value,
    )

    __table_args__ = (
        enum_check("status", EntityStatus, "ck_hostels_status"),
        UniqueConstraint("school_id", "code", name="uq_hostels_school_code"),
        Index("ix_hostels_school_status", "school_id", "status"),
    )


class HostelRoom(
    PKMixin, TimestampMixin, VersionMixin, SoftDeleteMixin, ActorMixin, Base
):
    __tablename__ = "hostel_rooms"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    hostel_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("hostels.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    building_name: Mapped[str | None] = mapped_column(String(120))
    floor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    room_number: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=EntityStatus.ACTIVE.value,
        server_default=EntityStatus.ACTIVE.value,
    )

    __table_args__ = (
        enum_check("status", EntityStatus, "ck_hostel_rooms_status"),
        UniqueConstraint("hostel_id", "room_number", name="uq_hostel_rooms_hostel_number"),
        Index("ix_hostel_rooms_school_hostel", "school_id", "hostel_id"),
    )


class HostelBed(
    PKMixin, TimestampMixin, VersionMixin, SoftDeleteMixin, ActorMixin, Base
):
    __tablename__ = "hostel_beds"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    room_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("hostel_rooms.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    bed_code: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=BedStatus.ACTIVE.value,
        server_default=BedStatus.ACTIVE.value,
    )

    __table_args__ = (
        enum_check("status", BedStatus, "ck_hostel_beds_status"),
        UniqueConstraint("room_id", "bed_code", name="uq_hostel_beds_room_code"),
        Index("ix_hostel_beds_school_room", "school_id", "room_id"),
    )


class HostelAllocation(PKMixin, TimestampMixin, VersionMixin, ActorMixin, Base):
    """Effective-dated allocation of a student to one bed."""

    __tablename__ = "hostel_allocations"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    student_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("students.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    bed_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("hostel_beds.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    allocated_from: Mapped[date] = mapped_column(Date, nullable=False)
    allocated_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=AllocationStatus.ACTIVE.value,
        server_default=AllocationStatus.ACTIVE.value,
    )
    notes: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        enum_check("status", AllocationStatus, "ck_hostel_allocations_status"),
        CheckConstraint(
            "allocated_to IS NULL OR allocated_to >= allocated_from",
            name="ck_hostel_allocations_date_order",
        ),
        Index("ix_hostel_allocations_school_student", "school_id", "student_id"),
        Index(
            "uq_hostel_allocations_one_active_bed",
            "bed_id",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
        Index(
            "uq_hostel_allocations_one_active_student",
            "student_id",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
    )
