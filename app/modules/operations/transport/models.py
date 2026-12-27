"""Transport models: routes, stops, vehicles, route assignments and student assignments."""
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
    AssignmentStatus,
    EntityStatus,
    VehicleStatus,
)


class TransportRoute(
    PKMixin, TimestampMixin, VersionMixin, SoftDeleteMixin, ActorMixin, Base
):
    __tablename__ = "transport_routes"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=EntityStatus.ACTIVE.value,
        server_default=EntityStatus.ACTIVE.value,
    )

    __table_args__ = (
        enum_check("status", EntityStatus, "ck_transport_routes_status"),
        UniqueConstraint("school_id", "code", name="uq_transport_routes_school_code"),
        Index("ix_transport_routes_school_status", "school_id", "status"),
    )


class TransportStop(
    PKMixin, TimestampMixin, VersionMixin, SoftDeleteMixin, ActorMixin, Base
):
    __tablename__ = "transport_stops"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    route_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("transport_routes.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    landmark: Mapped[str | None] = mapped_column(String(300))
    sequence_no: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=EntityStatus.ACTIVE.value,
        server_default=EntityStatus.ACTIVE.value,
    )

    __table_args__ = (
        enum_check("status", EntityStatus, "ck_transport_stops_status"),
        CheckConstraint("sequence_no >= 1", name="ck_transport_stops_sequence_positive"),
        UniqueConstraint("route_id", "sequence_no", name="uq_transport_stops_route_sequence"),
        UniqueConstraint("route_id", "name", name="uq_transport_stops_route_name"),
        Index("ix_transport_stops_school_route", "school_id", "route_id"),
    )


class Vehicle(
    PKMixin, TimestampMixin, VersionMixin, SoftDeleteMixin, ActorMixin, Base
):
    __tablename__ = "vehicles"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    registration_number: Mapped[str] = mapped_column(String(40), nullable=False)
    make: Mapped[str | None] = mapped_column(String(80))
    model: Mapped[str | None] = mapped_column(String(80))
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=VehicleStatus.ACTIVE.value,
        server_default=VehicleStatus.ACTIVE.value,
    )
    notes: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        enum_check("status", VehicleStatus, "ck_vehicles_status"),
        CheckConstraint("capacity > 0", name="ck_vehicles_capacity_positive"),
        UniqueConstraint(
            "school_id", "registration_number", name="uq_vehicles_school_registration"
        ),
        Index("ix_vehicles_school_status", "school_id", "status"),
    )


class TransportRouteAssignment(PKMixin, TimestampMixin, VersionMixin, ActorMixin, Base):
    """Effective-dated vehicle/driver/attendant assignment to a route."""

    __tablename__ = "transport_route_assignments"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    route_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("transport_routes.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    vehicle_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("vehicles.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    driver_employee_id: Mapped[str | None] = mapped_column(
        ULIDType, ForeignKey("employees.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    attendant_employee_id: Mapped[str | None] = mapped_column(
        ULIDType, ForeignKey("employees.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=AssignmentStatus.ACTIVE.value,
        server_default=AssignmentStatus.ACTIVE.value,
    )
    notes: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        enum_check("status", AssignmentStatus, "ck_transport_route_assignments_status"),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="ck_transport_route_assignments_date_order",
        ),
        CheckConstraint(
            "attendant_employee_id IS NULL OR driver_employee_id IS NULL "
            "OR driver_employee_id <> attendant_employee_id",
            name="ck_transport_route_assignments_distinct_staff",
        ),
        Index("ix_transport_route_assignments_school_route", "school_id", "route_id"),
        Index(
            "uq_transport_route_assignments_one_active",
            "route_id",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
    )


class StudentTransportAssignment(PKMixin, TimestampMixin, VersionMixin, ActorMixin, Base):
    """Effective-dated student route/stop assignment."""

    __tablename__ = "student_transport_assignments"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    student_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("students.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    route_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("transport_routes.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    stop_id: Mapped[str | None] = mapped_column(
        ULIDType, ForeignKey("transport_stops.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=AssignmentStatus.ACTIVE.value,
        server_default=AssignmentStatus.ACTIVE.value,
    )
    notes: Mapped[str | None] = mapped_column(Text)
    ended_reason: Mapped[str | None] = mapped_column(String(300))

    __table_args__ = (
        enum_check("status", AssignmentStatus, "ck_student_transport_assignments_status"),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="ck_student_transport_assignments_date_order",
        ),
        Index("ix_student_transport_assignments_school_route", "school_id", "route_id"),
        Index(
            "uq_student_transport_assignments_one_active",
            "student_id",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
    )
