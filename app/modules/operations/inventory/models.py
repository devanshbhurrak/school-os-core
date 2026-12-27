"""Inventory and asset models.

Stock is an immutable movement ledger (never a mutable quantity field). Durable
assets are separate records with assignment and event history.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Numeric,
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
    AssetAssignmentStatus,
    AssetCondition,
    AssetEventType,
    AssetStatus,
    EntityStatus,
    StockDirection,
    StockMovementType,
)


class InventoryCategory(
    PKMixin, TimestampMixin, VersionMixin, SoftDeleteMixin, ActorMixin, Base
):
    __tablename__ = "inventory_categories"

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
        enum_check("status", EntityStatus, "ck_inventory_categories_status"),
        UniqueConstraint("school_id", "code", name="uq_inventory_categories_school_code"),
    )


class InventoryLocation(
    PKMixin, TimestampMixin, VersionMixin, SoftDeleteMixin, ActorMixin, Base
):
    __tablename__ = "inventory_locations"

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
        enum_check("status", EntityStatus, "ck_inventory_locations_status"),
        UniqueConstraint("school_id", "code", name="uq_inventory_locations_school_code"),
    )


class InventoryItem(
    PKMixin, TimestampMixin, VersionMixin, SoftDeleteMixin, ActorMixin, Base
):
    __tablename__ = "inventory_items"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    category_id: Mapped[str | None] = mapped_column(
        ULIDType,
        ForeignKey("inventory_categories.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    unit: Mapped[str] = mapped_column(String(30), nullable=False)
    minimum_stock: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0"
    )
    description: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=EntityStatus.ACTIVE.value,
        server_default=EntityStatus.ACTIVE.value,
    )

    __table_args__ = (
        enum_check("status", EntityStatus, "ck_inventory_items_status"),
        CheckConstraint("minimum_stock >= 0", name="ck_inventory_items_min_stock_non_negative"),
        UniqueConstraint("school_id", "code", name="uq_inventory_items_school_code"),
        Index("ix_inventory_items_school_status", "school_id", "status"),
    )


class InventoryStockMovement(PKMixin, TimestampMixin, ActorMixin, Base):
    """Immutable stock ledger row. Every row adjusts one item at one location."""

    __tablename__ = "inventory_stock_movements"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    item_id: Mapped[str] = mapped_column(
        ULIDType,
        ForeignKey("inventory_items.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    location_id: Mapped[str] = mapped_column(
        ULIDType,
        ForeignKey("inventory_locations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    movement_type: Mapped[str] = mapped_column(String(20), nullable=False)
    direction: Mapped[str] = mapped_column(String(4), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    occurred_on: Mapped[date] = mapped_column(Date, nullable=False)
    reference: Mapped[str | None] = mapped_column(String(120))
    notes: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str | None] = mapped_column(String(100))
    transfer_group_id: Mapped[str | None] = mapped_column(String(26), index=True)

    __table_args__ = (
        enum_check("movement_type", StockMovementType, "ck_inventory_stock_movements_type"),
        enum_check("direction", StockDirection, "ck_inventory_stock_movements_direction"),
        CheckConstraint("quantity > 0", name="ck_inventory_stock_movements_quantity_positive"),
        Index(
            "ix_inventory_stock_movements_item_location",
            "item_id",
            "location_id",
        ),
        Index("ix_inventory_stock_movements_school_date", "school_id", "occurred_on"),
        Index(
            "uq_inventory_stock_movements_idempotency",
            "school_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
    )


class Asset(
    PKMixin, TimestampMixin, VersionMixin, SoftDeleteMixin, ActorMixin, Base
):
    __tablename__ = "assets"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    category_id: Mapped[str | None] = mapped_column(
        ULIDType,
        ForeignKey("inventory_categories.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    asset_code: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    serial_number: Mapped[str | None] = mapped_column(String(100))
    condition: Mapped[str] = mapped_column(
        String(20), nullable=False, default=AssetCondition.NEW.value,
        server_default=AssetCondition.NEW.value,
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=AssetStatus.ACTIVE.value,
        server_default=AssetStatus.ACTIVE.value,
    )
    acquired_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    description: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        enum_check("condition", AssetCondition, "ck_assets_condition"),
        enum_check("status", AssetStatus, "ck_assets_status"),
        UniqueConstraint("school_id", "asset_code", name="uq_assets_school_code"),
        Index("ix_assets_school_status", "school_id", "status"),
    )


class AssetAssignment(PKMixin, TimestampMixin, VersionMixin, ActorMixin, Base):
    """Effective-dated custody/location assignment for an asset."""

    __tablename__ = "asset_assignments"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    asset_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("assets.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    assigned_to_employee_id: Mapped[str | None] = mapped_column(
        ULIDType, ForeignKey("employees.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    location_id: Mapped[str | None] = mapped_column(
        ULIDType,
        ForeignKey("inventory_locations.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    assigned_from: Mapped[date] = mapped_column(Date, nullable=False)
    assigned_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=AssetAssignmentStatus.ACTIVE.value,
        server_default=AssetAssignmentStatus.ACTIVE.value,
    )
    notes: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        enum_check("status", AssetAssignmentStatus, "ck_asset_assignments_status"),
        CheckConstraint(
            "assigned_to IS NULL OR assigned_to >= assigned_from",
            name="ck_asset_assignments_date_order",
        ),
        CheckConstraint(
            "(assigned_to_employee_id IS NOT NULL AND location_id IS NULL) OR "
            "(assigned_to_employee_id IS NULL AND location_id IS NOT NULL)",
            name="ck_asset_assignments_target",
        ),
        Index("ix_asset_assignments_school_asset", "school_id", "asset_id"),
        Index(
            "uq_asset_assignments_one_active",
            "asset_id",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
    )


class AssetEvent(PKMixin, TimestampMixin, ActorMixin, Base):
    """Immutable asset lifecycle history (maintenance, condition, transfer, disposal)."""

    __tablename__ = "asset_events"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    asset_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("assets.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(24), nullable=False)
    event_date: Mapped[date] = mapped_column(Date, nullable=False)
    from_location_id: Mapped[str | None] = mapped_column(
        ULIDType,
        ForeignKey("inventory_locations.id", ondelete="RESTRICT"),
        nullable=True,
    )
    to_location_id: Mapped[str | None] = mapped_column(
        ULIDType,
        ForeignKey("inventory_locations.id", ondelete="RESTRICT"),
        nullable=True,
    )
    condition_from: Mapped[str | None] = mapped_column(String(20))
    condition_to: Mapped[str | None] = mapped_column(String(20))
    notes: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        enum_check("event_type", AssetEventType, "ck_asset_events_type"),
        Index("ix_asset_events_school_asset", "school_id", "asset_id"),
    )
