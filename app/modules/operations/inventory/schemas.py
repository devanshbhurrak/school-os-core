"""Inventory and asset request/response schemas."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.operations.enums import (
    AssetAssignmentStatus,
    AssetCondition,
    AssetEventType,
    AssetStatus,
    EntityStatus,
    StockDirection,
    StockMovementType,
)


class CategoryCreate(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=500)


class CategoryUpdate(BaseModel):
    code: str | None = Field(default=None, min_length=1, max_length=40)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=500)
    version: int = Field(ge=1)


class CategoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    code: str
    name: str
    description: str | None
    status: EntityStatus
    archived_at: datetime | None
    version: int
    created_at: datetime
    updated_at: datetime


class VersionedAction(BaseModel):
    version: int = Field(ge=1)


class LocationCreate(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=500)


class LocationUpdate(BaseModel):
    code: str | None = Field(default=None, min_length=1, max_length=40)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=500)
    version: int = Field(ge=1)


class LocationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    code: str
    name: str
    description: str | None
    status: EntityStatus
    archived_at: datetime | None
    version: int
    created_at: datetime
    updated_at: datetime


class ItemCreate(BaseModel):
    category_id: str | None = None
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=200)
    unit: str = Field(min_length=1, max_length=30)
    minimum_stock: Decimal = Field(default=Decimal("0"), ge=0)
    description: str | None = Field(default=None, max_length=500)


class ItemUpdate(BaseModel):
    category_id: str | None = None
    code: str | None = Field(default=None, min_length=1, max_length=40)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    unit: str | None = Field(default=None, min_length=1, max_length=30)
    minimum_stock: Decimal | None = Field(default=None, ge=0)
    description: str | None = Field(default=None, max_length=500)
    version: int = Field(ge=1)


class ItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    category_id: str | None
    category_name: str | None = None
    code: str
    name: str
    unit: str
    minimum_stock: Decimal
    description: str | None
    status: EntityStatus
    archived_at: datetime | None
    version: int
    created_at: datetime
    updated_at: datetime
    total_stock: Decimal | None = None


class StockMovementCreate(BaseModel):
    item_id: str
    movement_type: StockMovementType
    location_id: str
    to_location_id: str | None = None
    direction: StockDirection | None = None
    quantity: Decimal = Field(gt=0, le=Decimal("9999999999.99"))
    occurred_on: date | None = None
    reference: str | None = Field(default=None, max_length=120)
    notes: str | None = None
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=100)


class StockMovementRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    item_id: str
    item_name: str | None = None
    location_id: str
    location_name: str | None = None
    movement_type: StockMovementType
    direction: StockDirection
    quantity: Decimal
    occurred_on: date
    reference: str | None
    notes: str | None
    idempotency_key: str | None
    transfer_group_id: str | None
    created_by_id: str | None
    created_at: datetime


class StockBalanceRead(BaseModel):
    item_id: str
    item_code: str
    item_name: str
    unit: str
    location_id: str
    location_code: str
    location_name: str
    quantity: Decimal
    minimum_stock: Decimal | None = None


class MovementResult(BaseModel):
    movements: list[StockMovementRead]
    idempotent_replay: bool = False


class AssetCreate(BaseModel):
    category_id: str | None = None
    asset_code: str = Field(min_length=1, max_length=50)
    name: str = Field(min_length=1, max_length=200)
    serial_number: str | None = Field(default=None, max_length=100)
    condition: AssetCondition = AssetCondition.NEW
    acquired_on: date | None = None
    description: str | None = None


class AssetUpdate(BaseModel):
    category_id: str | None = None
    asset_code: str | None = Field(default=None, min_length=1, max_length=50)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    serial_number: str | None = Field(default=None, max_length=100)
    condition: AssetCondition | None = None
    status: AssetStatus | None = None
    acquired_on: date | None = None
    description: str | None = None
    version: int = Field(ge=1)


class AssetRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    category_id: str | None
    category_name: str | None = None
    asset_code: str
    name: str
    serial_number: str | None
    condition: AssetCondition
    status: AssetStatus
    acquired_on: date | None
    description: str | None
    archived_at: datetime | None
    version: int
    created_at: datetime
    updated_at: datetime
    current_location_name: str | None = None
    current_custodian_name: str | None = None


class AssetAssignmentCreate(BaseModel):
    asset_id: str
    assigned_to_employee_id: str | None = None
    location_id: str | None = None
    assigned_from: date
    notes: str | None = None


class AssetAssignmentEnd(BaseModel):
    version: int = Field(ge=1)
    assigned_to: date


class AssetAssignmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    asset_id: str
    asset_code: str | None = None
    asset_name: str | None = None
    assigned_to_employee_id: str | None
    employee_name: str | None = None
    location_id: str | None
    location_name: str | None = None
    assigned_from: date
    assigned_to: date | None
    status: AssetAssignmentStatus
    notes: str | None
    version: int
    created_at: datetime
    updated_at: datetime


class AssetEventCreate(BaseModel):
    asset_id: str
    event_type: AssetEventType
    event_date: date
    from_location_id: str | None = None
    to_location_id: str | None = None
    condition_to: AssetCondition | None = None
    notes: str | None = None


class AssetEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    asset_id: str
    asset_code: str | None = None
    asset_name: str | None = None
    event_type: AssetEventType
    event_date: date
    from_location_id: str | None
    to_location_id: str | None
    condition_from: str | None
    condition_to: str | None
    notes: str | None
    created_by_id: str | None
    created_at: datetime
