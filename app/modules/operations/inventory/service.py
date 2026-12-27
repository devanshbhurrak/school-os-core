"""Inventory and asset business logic.

Stock is an append-only movement ledger. Every deduction runs under a
transaction-scoped advisory lock per item, so concurrent issues cannot drive
the ledger balance negative. Retryable writes accept an idempotency key.
"""
from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext
from app.core.errors import ConflictError, InvalidRequestError, NotFoundError, StaleResourceError
from app.core.pagination import CursorPage, CursorParams, OffsetPage, OffsetParams
from app.db.types import gen_ulid
from app.modules.hr.common import school_local_today
from app.modules.hr.employees.models import Employee
from app.modules.operations.common import advisory_lock, require_school, snapshot
from app.modules.operations.enums import (
    AssetAssignmentStatus,
    AssetEventType,
    AssetStatus,
    EntityStatus,
    StockDirection,
    StockMovementType,
)
from app.modules.operations.inventory import repository
from app.modules.operations.inventory.models import (
    Asset,
    AssetAssignment,
    AssetEvent,
    InventoryCategory,
    InventoryItem,
    InventoryLocation,
    InventoryStockMovement,
)
from app.modules.operations.inventory.schemas import (
    AssetAssignmentCreate,
    AssetAssignmentEnd,
    AssetAssignmentRead,
    AssetCreate,
    AssetEventCreate,
    AssetEventRead,
    AssetRead,
    AssetUpdate,
    CategoryCreate,
    CategoryUpdate,
    ItemCreate,
    ItemRead,
    ItemUpdate,
    LocationCreate,
    LocationUpdate,
    MovementResult,
    StockBalanceRead,
    StockMovementCreate,
    StockMovementRead,
)
from app.modules.people.models import Person
from app.modules.platform_.audit.service import audit

_CATEGORY_FIELDS = ["code", "name", "description", "status"]
_LOCATION_FIELDS = ["code", "name", "description", "status"]
_ITEM_FIELDS = [
    "category_id",
    "code",
    "name",
    "unit",
    "minimum_stock",
    "description",
    "status",
]
_MOVEMENT_FIELDS = [
    "item_id",
    "location_id",
    "movement_type",
    "direction",
    "quantity",
    "occurred_on",
    "reference",
    "idempotency_key",
    "transfer_group_id",
]
_ASSET_FIELDS = [
    "category_id",
    "asset_code",
    "name",
    "serial_number",
    "condition",
    "status",
    "acquired_on",
]
_ASSET_ASSIGNMENT_FIELDS = [
    "asset_id",
    "assigned_to_employee_id",
    "location_id",
    "assigned_from",
    "assigned_to",
    "status",
]
_ASSET_EVENT_FIELDS = [
    "asset_id",
    "event_type",
    "event_date",
    "from_location_id",
    "to_location_id",
    "condition_from",
    "condition_to",
]

_IN_TYPES = {
    StockMovementType.OPENING.value,
    StockMovementType.RECEIPT.value,
    StockMovementType.RETURN.value,
}
_OUT_TYPES = {
    StockMovementType.ISSUE.value,
    StockMovementType.DAMAGE.value,
    StockMovementType.LOSS.value,
    StockMovementType.WRITE_OFF.value,
}
_TERMINAL_ASSET_STATUSES = {
    AssetStatus.RETIRED.value,
    AssetStatus.DISPOSED.value,
    AssetStatus.LOST.value,
}
_INACTIVE_EMPLOYEE_STATUSES = ("RESIGNED", "TERMINATED", "RETIRED", "INACTIVE")


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------
async def _get_category_or_404(
    session: AsyncSession, school_id: str, category_id: str
) -> InventoryCategory:
    category = await repository.get_category(session, school_id, category_id)
    if category is None:
        raise NotFoundError(
            "The inventory category was not found.", code="INVENTORY_CATEGORY_NOT_FOUND"
        )
    return category


async def _get_location_or_404(
    session: AsyncSession, school_id: str, location_id: str
) -> InventoryLocation:
    location = await repository.get_location(session, school_id, location_id)
    if location is None:
        raise NotFoundError(
            "The stock location was not found.", code="INVENTORY_LOCATION_NOT_FOUND"
        )
    return location


async def _get_item_or_404(session: AsyncSession, school_id: str, item_id: str) -> InventoryItem:
    item = await repository.get_item(session, school_id, item_id)
    if item is None:
        raise NotFoundError("The inventory item was not found.", code="INVENTORY_ITEM_NOT_FOUND")
    return item


async def _get_asset_or_404(session: AsyncSession, school_id: str, asset_id: str) -> Asset:
    asset = await repository.get_asset(session, school_id, asset_id)
    if asset is None:
        raise NotFoundError("The asset was not found.", code="ASSET_NOT_FOUND")
    return asset


async def _validate_active_category(
    session: AsyncSession, school_id: str, category_id: str | None
) -> None:
    if category_id is None:
        return
    category = await _get_category_or_404(session, school_id, category_id)
    if category.status != EntityStatus.ACTIVE.value or category.archived_at is not None:
        raise ConflictError(
            "The inventory category is not active.", code="INVENTORY_CATEGORY_NOT_ACTIVE"
        )


async def _validate_active_location(
    session: AsyncSession, school_id: str, location_id: str | None
) -> None:
    if location_id is None:
        return
    location = await _get_location_or_404(session, school_id, location_id)
    if location.status != EntityStatus.ACTIVE.value or location.archived_at is not None:
        raise ConflictError(
            "The stock location is not active.", code="INVENTORY_LOCATION_NOT_ACTIVE"
        )


async def _validate_active_employee(
    session: AsyncSession, school_id: str, employee_id: str
) -> Employee:
    employee = (
        await session.scalars(
            select(Employee).where(
                Employee.id == employee_id,
                Employee.school_id == school_id,
                Employee.deleted_at.is_(None),
            )
        )
    ).first()
    if employee is None:
        raise NotFoundError("The employee was not found.", code="EMPLOYEE_NOT_FOUND")
    if employee.archived_at is not None or employee.status in _INACTIVE_EMPLOYEE_STATUSES:
        raise ConflictError(
            "The employee is not active and cannot receive an asset.", code="EMPLOYEE_INACTIVE"
        )
    return employee


async def _category_names(session: AsyncSession, school_id: str, ids: set[str]) -> dict[str, str]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    rows = (
        await session.execute(
            select(InventoryCategory.id, InventoryCategory.name).where(
                InventoryCategory.school_id == school_id, InventoryCategory.id.in_(ids)
            )
        )
    ).all()
    return {cid: name for cid, name in rows}


async def _location_names(session: AsyncSession, school_id: str, ids: set[str]) -> dict[str, str]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    rows = (
        await session.execute(
            select(InventoryLocation.id, InventoryLocation.name).where(
                InventoryLocation.school_id == school_id, InventoryLocation.id.in_(ids)
            )
        )
    ).all()
    return {lid: name for lid, name in rows}


async def _employee_names(session: AsyncSession, school_id: str, ids: set[str]) -> dict[str, str]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    rows = (
        await session.execute(
            select(Employee.id, Person.first_name, Person.last_name)
            .join(Person, Employee.person_id == Person.id)
            .where(Employee.school_id == school_id, Employee.id.in_(ids))
        )
    ).all()
    return {eid: f"{first} {last}".strip() for eid, first, last in rows}


# ---------------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------------
async def list_categories(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    search: str | None = None,
    status: str | None = None,
    include_archived: bool = False,
) -> CursorPage[InventoryCategory]:
    school_id = require_school(ctx)
    return await repository.list_categories(
        session,
        school_id,
        params,
        search=search,
        status=status,
        include_archived=include_archived,
    )


async def get_category(
    session: AsyncSession, ctx: RequestContext, category_id: str
) -> InventoryCategory:
    return await _get_category_or_404(session, require_school(ctx), category_id)


async def create_category(
    session: AsyncSession, ctx: RequestContext, data: CategoryCreate
) -> InventoryCategory:
    school_id = require_school(ctx)
    if await repository.get_category_by_code(session, school_id, data.code):
        raise ConflictError(
            "An inventory category with this code already exists.",
            code="INVENTORY_CATEGORY_CODE_TAKEN",
        )
    category = InventoryCategory(
        school_id=school_id,
        organization_id=ctx.organization_id,
        code=data.code.strip(),
        name=data.name.strip(),
        description=data.description,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(category)
    await session.flush()
    await audit(
        session,
        ctx,
        action="INVENTORY_CATEGORY_CREATED",
        entity_type="inventory_category",
        entity_id=category.id,
        summary=f"Inventory category {category.code} created",
        after=snapshot(category, _CATEGORY_FIELDS),
    )
    return category


async def update_category(
    session: AsyncSession, ctx: RequestContext, category: InventoryCategory, data: CategoryUpdate
) -> InventoryCategory:
    if category.version != data.version:
        raise StaleResourceError()
    if category.archived_at is not None or category.status == EntityStatus.ARCHIVED.value:
        raise ConflictError(
            "This category is archived and cannot be modified.", code="CATEGORY_ARCHIVED"
        )
    payload = data.model_dump(exclude_unset=True, exclude={"version"})
    if payload.get("code"):
        payload["code"] = payload["code"].strip()
        other = await repository.get_category_by_code(session, category.school_id, payload["code"])
        if other is not None and other.id != category.id:
            raise ConflictError(
                "An inventory category with this code already exists.",
                code="INVENTORY_CATEGORY_CODE_TAKEN",
            )
    if payload.get("name"):
        payload["name"] = payload["name"].strip()
    before = snapshot(category, _CATEGORY_FIELDS)
    for field, value in payload.items():
        setattr(category, field, value)
    category.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="INVENTORY_CATEGORY_UPDATED",
        entity_type="inventory_category",
        entity_id=category.id,
        summary=f"Inventory category {category.code} updated",
        before=before,
        after=snapshot(category, _CATEGORY_FIELDS),
    )
    return category


async def archive_category(
    session: AsyncSession, ctx: RequestContext, category: InventoryCategory, version: int
) -> InventoryCategory:
    if category.version != version:
        raise StaleResourceError()
    if category.archived_at is not None:
        raise ConflictError(
            "This category is already archived.", code="CATEGORY_ALREADY_ARCHIVED"
        )
    if await repository.count_active_items_in_category(session, category.school_id, category.id):
        raise ConflictError(
            "Archive or move the items in this category first.", code="CATEGORY_IN_USE"
        )
    if await repository.count_active_assets_in_category(session, category.school_id, category.id):
        raise ConflictError(
            "Archive or move the assets in this category first.", code="CATEGORY_IN_USE"
        )
    before = snapshot(category, _CATEGORY_FIELDS)
    category.status = EntityStatus.ARCHIVED.value
    category.archived_at = datetime.now(UTC)
    category.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="INVENTORY_CATEGORY_ARCHIVED",
        entity_type="inventory_category",
        entity_id=category.id,
        summary=f"Inventory category {category.code} archived",
        before=before,
        after=snapshot(category, _CATEGORY_FIELDS),
    )
    return category


# ---------------------------------------------------------------------------
# Locations
# ---------------------------------------------------------------------------
async def list_locations(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    search: str | None = None,
    status: str | None = None,
    include_archived: bool = False,
) -> CursorPage[InventoryLocation]:
    school_id = require_school(ctx)
    return await repository.list_locations(
        session,
        school_id,
        params,
        search=search,
        status=status,
        include_archived=include_archived,
    )


async def get_location(
    session: AsyncSession, ctx: RequestContext, location_id: str
) -> InventoryLocation:
    return await _get_location_or_404(session, require_school(ctx), location_id)


async def create_location(
    session: AsyncSession, ctx: RequestContext, data: LocationCreate
) -> InventoryLocation:
    school_id = require_school(ctx)
    if await repository.get_location_by_code(session, school_id, data.code):
        raise ConflictError(
            "A stock location with this code already exists.",
            code="INVENTORY_LOCATION_CODE_TAKEN",
        )
    location = InventoryLocation(
        school_id=school_id,
        organization_id=ctx.organization_id,
        code=data.code.strip(),
        name=data.name.strip(),
        description=data.description,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(location)
    await session.flush()
    await audit(
        session,
        ctx,
        action="INVENTORY_LOCATION_CREATED",
        entity_type="inventory_location",
        entity_id=location.id,
        summary=f"Stock location {location.code} created",
        after=snapshot(location, _LOCATION_FIELDS),
    )
    return location


async def update_location(
    session: AsyncSession, ctx: RequestContext, location: InventoryLocation, data: LocationUpdate
) -> InventoryLocation:
    if location.version != data.version:
        raise StaleResourceError()
    if location.archived_at is not None or location.status == EntityStatus.ARCHIVED.value:
        raise ConflictError(
            "This location is archived and cannot be modified.", code="LOCATION_ARCHIVED"
        )
    payload = data.model_dump(exclude_unset=True, exclude={"version"})
    if payload.get("code"):
        payload["code"] = payload["code"].strip()
        other = await repository.get_location_by_code(session, location.school_id, payload["code"])
        if other is not None and other.id != location.id:
            raise ConflictError(
                "A stock location with this code already exists.",
                code="INVENTORY_LOCATION_CODE_TAKEN",
            )
    if payload.get("name"):
        payload["name"] = payload["name"].strip()
    before = snapshot(location, _LOCATION_FIELDS)
    for field, value in payload.items():
        setattr(location, field, value)
    location.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="INVENTORY_LOCATION_UPDATED",
        entity_type="inventory_location",
        entity_id=location.id,
        summary=f"Stock location {location.code} updated",
        before=before,
        after=snapshot(location, _LOCATION_FIELDS),
    )
    return location


async def archive_location(
    session: AsyncSession, ctx: RequestContext, location: InventoryLocation, version: int
) -> InventoryLocation:
    if location.version != version:
        raise StaleResourceError()
    if location.archived_at is not None:
        raise ConflictError(
            "This location is already archived.", code="LOCATION_ALREADY_ARCHIVED"
        )
    if await repository.count_active_location_assignments(
        session, location.school_id, location.id
    ):
        raise ConflictError(
            "End or move the assets assigned to this location first.",
            code="LOCATION_IN_USE",
        )
    before = snapshot(location, _LOCATION_FIELDS)
    location.status = EntityStatus.ARCHIVED.value
    location.archived_at = datetime.now(UTC)
    location.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="INVENTORY_LOCATION_ARCHIVED",
        entity_type="inventory_location",
        entity_id=location.id,
        summary=f"Stock location {location.code} archived",
        before=before,
        after=snapshot(location, _LOCATION_FIELDS),
    )
    return location


# ---------------------------------------------------------------------------
# Items
# ---------------------------------------------------------------------------
async def _present_item(session: AsyncSession, item: InventoryItem) -> ItemRead:
    categories = await _category_names(
        session, item.school_id, {item.category_id} if item.category_id else set()
    )
    totals = await repository.item_total_stock(session, item.school_id, {item.id})
    return ItemRead.model_validate(item).model_copy(
        update={
            "category_name": categories.get(item.category_id) if item.category_id else None,
            "total_stock": totals.get(item.id, Decimal("0")),
        }
    )


async def list_items(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    category_id: str | None = None,
    search: str | None = None,
    status: str | None = None,
    include_archived: bool = False,
) -> CursorPage[ItemRead]:
    school_id = require_school(ctx)
    page = await repository.list_items(
        session,
        school_id,
        params,
        category_id=category_id,
        search=search,
        status=status,
        include_archived=include_archived,
    )
    categories = await _category_names(
        session, school_id, {i.category_id for i in page.items if i.category_id}
    )
    totals = await repository.item_total_stock(session, school_id, {i.id for i in page.items})
    items = [
        ItemRead.model_validate(i).model_copy(
            update={
                "category_name": categories.get(i.category_id) if i.category_id else None,
                "total_stock": totals.get(i.id, Decimal("0")),
            }
        )
        for i in page.items
    ]
    return CursorPage[ItemRead](items=items, next_cursor=page.next_cursor, has_more=page.has_more)


async def get_item(session: AsyncSession, ctx: RequestContext, item_id: str) -> ItemRead:
    item = await _get_item_or_404(session, require_school(ctx), item_id)
    return await _present_item(session, item)


async def get_item_model(session: AsyncSession, ctx: RequestContext, item_id: str) -> InventoryItem:
    return await _get_item_or_404(session, require_school(ctx), item_id)


async def create_item(session: AsyncSession, ctx: RequestContext, data: ItemCreate) -> ItemRead:
    school_id = require_school(ctx)
    await _validate_active_category(session, school_id, data.category_id)
    if await repository.get_item_by_code(session, school_id, data.code):
        raise ConflictError(
            "An inventory item with this code already exists.",
            code="INVENTORY_ITEM_CODE_TAKEN",
        )
    item = InventoryItem(
        school_id=school_id,
        organization_id=ctx.organization_id,
        category_id=data.category_id,
        code=data.code.strip(),
        name=data.name.strip(),
        unit=data.unit.strip(),
        minimum_stock=data.minimum_stock,
        description=data.description,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(item)
    await session.flush()
    await audit(
        session,
        ctx,
        action="INVENTORY_ITEM_CREATED",
        entity_type="inventory_item",
        entity_id=item.id,
        summary=f"Inventory item {item.code} created",
        after=snapshot(item, _ITEM_FIELDS),
    )
    return await _present_item(session, item)


async def update_item(
    session: AsyncSession, ctx: RequestContext, item: InventoryItem, data: ItemUpdate
) -> InventoryItem:
    if item.version != data.version:
        raise StaleResourceError()
    if item.archived_at is not None or item.status == EntityStatus.ARCHIVED.value:
        raise ConflictError(
            "This item is archived and cannot be modified.", code="ITEM_ARCHIVED"
        )
    payload = data.model_dump(exclude_unset=True, exclude={"version"})
    if "category_id" in payload:
        await _validate_active_category(session, item.school_id, payload["category_id"])
    if payload.get("code"):
        payload["code"] = payload["code"].strip()
        other = await repository.get_item_by_code(session, item.school_id, payload["code"])
        if other is not None and other.id != item.id:
            raise ConflictError(
                "An inventory item with this code already exists.",
                code="INVENTORY_ITEM_CODE_TAKEN",
            )
    if payload.get("name"):
        payload["name"] = payload["name"].strip()
    if payload.get("unit"):
        payload["unit"] = payload["unit"].strip()
    before = snapshot(item, _ITEM_FIELDS)
    for field, value in payload.items():
        setattr(item, field, value)
    item.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="INVENTORY_ITEM_UPDATED",
        entity_type="inventory_item",
        entity_id=item.id,
        summary=f"Inventory item {item.code} updated",
        before=before,
        after=snapshot(item, _ITEM_FIELDS),
    )
    return item


async def archive_item(
    session: AsyncSession, ctx: RequestContext, item: InventoryItem, version: int
) -> InventoryItem:
    if item.version != version:
        raise StaleResourceError()
    if item.archived_at is not None:
        raise ConflictError("This item is already archived.", code="ITEM_ALREADY_ARCHIVED")
    await advisory_lock(session, f"inventory-stock:{item.school_id}:{item.id}")
    totals = await repository.item_total_stock(session, item.school_id, {item.id})
    if totals.get(item.id, Decimal("0")) != Decimal("0"):
        raise ConflictError(
            "Stock must be zero before archiving this item.", code="ITEM_HAS_STOCK"
        )
    before = snapshot(item, _ITEM_FIELDS)
    item.status = EntityStatus.ARCHIVED.value
    item.archived_at = datetime.now(UTC)
    item.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="INVENTORY_ITEM_ARCHIVED",
        entity_type="inventory_item",
        entity_id=item.id,
        summary=f"Inventory item {item.code} archived",
        before=before,
        after=snapshot(item, _ITEM_FIELDS),
    )
    return item


# ---------------------------------------------------------------------------
# Stock movements
# ---------------------------------------------------------------------------
async def _present_movements(
    session: AsyncSession, school_id: str, rows: list[InventoryStockMovement]
) -> list[StockMovementRead]:
    item_ids = {r.item_id for r in rows}
    location_ids = {r.location_id for r in rows}
    item_names = {}
    if item_ids:
        item_names = {
            iid: name
            for iid, name in (
                await session.execute(
                    select(InventoryItem.id, InventoryItem.name).where(
                        InventoryItem.school_id == school_id,
                        InventoryItem.id.in_(item_ids),
                    )
                )
            ).all()
        }
    locations = await _location_names(session, school_id, location_ids)
    return [
        StockMovementRead.model_validate(r).model_copy(
            update={
                "item_name": item_names.get(r.item_id),
                "location_name": locations.get(r.location_id),
            }
        )
        for r in rows
    ]


async def list_movements(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    item_id: str | None = None,
    location_id: str | None = None,
    movement_type: str | None = None,
) -> CursorPage[StockMovementRead]:
    school_id = require_school(ctx)
    page = await repository.list_movements(
        session,
        school_id,
        params,
        item_id=item_id,
        location_id=location_id,
        movement_type=movement_type,
    )
    items = await _present_movements(session, school_id, page.items)
    return CursorPage[StockMovementRead](
        items=items, next_cursor=page.next_cursor, has_more=page.has_more
    )


async def get_movement(
    session: AsyncSession, ctx: RequestContext, movement_id: str
) -> StockMovementRead:
    school_id = require_school(ctx)
    movement = await repository.get_movement(session, school_id, movement_id)
    if movement is None:
        raise NotFoundError(
            "The stock movement was not found.", code="INVENTORY_MOVEMENT_NOT_FOUND"
        )
    return (await _present_movements(session, school_id, [movement]))[0]


async def list_balances(
    session: AsyncSession,
    ctx: RequestContext,
    params: OffsetParams,
    *,
    item_id: str | None = None,
    location_id: str | None = None,
    low_stock_only: bool = False,
) -> OffsetPage[StockBalanceRead]:
    school_id = require_school(ctx)
    page = await repository.balances(
        session,
        school_id,
        params,
        item_id=item_id,
        location_id=location_id,
        low_stock_only=low_stock_only,
    )
    items = [StockBalanceRead(**row) for row in page.items]
    return OffsetPage[StockBalanceRead](
        items=items, total=page.total, page=page.page, page_size=page.page_size
    )


async def create_stock_movement(
    session: AsyncSession, ctx: RequestContext, data: StockMovementCreate
) -> MovementResult:
    school_id = require_school(ctx)
    key = data.idempotency_key.strip() if data.idempotency_key else None
    if key:
        await advisory_lock(session, f"inventory-idempotency:{school_id}:{key}")
        existing = await repository.movement_by_idempotency_key(session, school_id, key)
        if existing is not None:
            if existing.transfer_group_id:
                rows = await repository.movements_by_transfer_group(
                    session, school_id, existing.transfer_group_id
                )
            else:
                rows = [existing]
            return MovementResult(
                movements=await _present_movements(session, school_id, rows),
                idempotent_replay=True,
            )

    item = await _get_item_or_404(session, school_id, data.item_id)
    if item.status != EntityStatus.ACTIVE.value or item.archived_at is not None:
        raise ConflictError("The inventory item is not active.", code="ITEM_NOT_ACTIVE")
    location = await _get_location_or_404(session, school_id, data.location_id)
    if location.status != EntityStatus.ACTIVE.value or location.archived_at is not None:
        raise ConflictError(
            "The stock location is not active.", code="INVENTORY_LOCATION_NOT_ACTIVE"
        )
    movement_type = data.movement_type.value
    today = data.occurred_on or await school_local_today(session, school_id)

    await advisory_lock(session, f"inventory-stock:{school_id}:{item.id}")

    if movement_type == StockMovementType.TRANSFER.value:
        if data.direction is not None:
            raise InvalidRequestError(
                "Transfers derive their direction from the locations.",
                code="STOCK_DIRECTION_NOT_ALLOWED",
            )
        if not data.to_location_id:
            raise InvalidRequestError(
                "A transfer requires a destination location.",
                code="TRANSFER_DESTINATION_REQUIRED",
            )
        if data.to_location_id == location.id:
            raise InvalidRequestError(
                "The source and destination locations must be different.",
                code="TRANSFER_SAME_LOCATION",
            )
        destination = await _get_location_or_404(session, school_id, data.to_location_id)
        if destination.status != EntityStatus.ACTIVE.value or destination.archived_at is not None:
            raise ConflictError(
                "The destination location is not active.",
                code="INVENTORY_LOCATION_NOT_ACTIVE",
            )
        available = await repository.stock_at_location(
            session, school_id, item.id, location.id
        )
        if available < data.quantity:
            raise ConflictError(
                "Insufficient stock at the source location.",
                code="INSUFFICIENT_STOCK",
                details={"available": float(available), "requested": float(data.quantity)},
            )
        group_id = gen_ulid()
        out_row = InventoryStockMovement(
            school_id=school_id,
            organization_id=ctx.organization_id,
            item_id=item.id,
            location_id=location.id,
            movement_type=movement_type,
            direction=StockDirection.OUT.value,
            quantity=data.quantity,
            occurred_on=today,
            reference=data.reference,
            notes=data.notes,
            idempotency_key=key,
            transfer_group_id=group_id,
            created_by_id=ctx.user_id,
        )
        in_row = InventoryStockMovement(
            school_id=school_id,
            organization_id=ctx.organization_id,
            item_id=item.id,
            location_id=destination.id,
            movement_type=movement_type,
            direction=StockDirection.IN.value,
            quantity=data.quantity,
            occurred_on=today,
            reference=data.reference,
            notes=data.notes,
            idempotency_key=None,
            transfer_group_id=group_id,
            created_by_id=ctx.user_id,
        )
        session.add_all([out_row, in_row])
        await session.flush()
        for row in (out_row, in_row):
            await audit(
                session,
                ctx,
                action="INVENTORY_STOCK_MOVEMENT_CREATED",
                entity_type="inventory_stock_movement",
                entity_id=row.id,
                summary=f"Stock transfer {row.direction} at {row.location_id}",
                after=snapshot(row, _MOVEMENT_FIELDS),
            )
        return MovementResult(
            movements=await _present_movements(session, school_id, [out_row, in_row])
        )

    if data.to_location_id is not None:
        raise InvalidRequestError(
            "Only transfers may specify a destination location.",
            code="INVALID_TRANSFER_TARGET",
        )
    if movement_type == StockMovementType.ADJUSTMENT.value:
        if data.direction is None:
            raise InvalidRequestError(
                "An adjustment requires a direction (IN or OUT).",
                code="STOCK_DIRECTION_REQUIRED",
            )
        direction = data.direction.value
    elif movement_type in _IN_TYPES:
        if data.direction is not None:
            raise InvalidRequestError(
                "This movement type always increases stock.",
                code="STOCK_DIRECTION_NOT_ALLOWED",
            )
        direction = StockDirection.IN.value
    elif movement_type in _OUT_TYPES:
        if data.direction is not None:
            raise InvalidRequestError(
                "This movement type always decreases stock.",
                code="STOCK_DIRECTION_NOT_ALLOWED",
            )
        direction = StockDirection.OUT.value
    else:
        raise InvalidRequestError("Unsupported stock movement type.", code="INVALID_MOVEMENT_TYPE")

    if direction == StockDirection.OUT.value:
        available = await repository.stock_at_location(session, school_id, item.id, location.id)
        if available < data.quantity:
            raise ConflictError(
                "Insufficient stock at this location.",
                code="INSUFFICIENT_STOCK",
                details={"available": float(available), "requested": float(data.quantity)},
            )
    row = InventoryStockMovement(
        school_id=school_id,
        organization_id=ctx.organization_id,
        item_id=item.id,
        location_id=location.id,
        movement_type=movement_type,
        direction=direction,
        quantity=data.quantity,
        occurred_on=today,
        reference=data.reference,
        notes=data.notes,
        idempotency_key=key,
        created_by_id=ctx.user_id,
    )
    session.add(row)
    await session.flush()
    await audit(
        session,
        ctx,
        action="INVENTORY_STOCK_MOVEMENT_CREATED",
        entity_type="inventory_stock_movement",
        entity_id=row.id,
        summary=f"Stock {movement_type} recorded",
        after=snapshot(row, _MOVEMENT_FIELDS),
    )
    return MovementResult(movements=await _present_movements(session, school_id, [row]))


# ---------------------------------------------------------------------------
# Assets
# ---------------------------------------------------------------------------
async def _present_assets(session: AsyncSession, assets: list[Asset]) -> list[AssetRead]:
    if not assets:
        return []
    school_id = assets[0].school_id
    categories = await _category_names(
        session, school_id, {a.category_id for a in assets if a.category_id}
    )
    active = await repository.list_active_asset_assignments(
        session, school_id, {a.id for a in assets}
    )
    location_ids = {a.location_id for a in active.values() if a.location_id}
    employee_ids = {
        a.assigned_to_employee_id for a in active.values() if a.assigned_to_employee_id
    }
    locations = await _location_names(session, school_id, location_ids)
    employees = await _employee_names(session, school_id, employee_ids)
    result = []
    for asset in assets:
        assignment = active.get(asset.id)
        result.append(
            AssetRead.model_validate(asset).model_copy(
                update={
                    "category_name": categories.get(asset.category_id)
                    if asset.category_id
                    else None,
                    "current_location_name": locations.get(assignment.location_id)
                    if assignment and assignment.location_id
                    else None,
                    "current_custodian_name": employees.get(assignment.assigned_to_employee_id)
                    if assignment and assignment.assigned_to_employee_id
                    else None,
                }
            )
        )
    return result


async def list_assets(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    category_id: str | None = None,
    status: str | None = None,
    condition: str | None = None,
    search: str | None = None,
    include_archived: bool = False,
) -> CursorPage[AssetRead]:
    school_id = require_school(ctx)
    page = await repository.list_assets(
        session,
        school_id,
        params,
        category_id=category_id,
        status=status,
        condition=condition,
        search=search,
        include_archived=include_archived,
    )
    items = await _present_assets(session, page.items)
    return CursorPage[AssetRead](
        items=items, next_cursor=page.next_cursor, has_more=page.has_more
    )


async def get_asset(session: AsyncSession, ctx: RequestContext, asset_id: str) -> AssetRead:
    asset = await _get_asset_or_404(session, require_school(ctx), asset_id)
    return (await _present_assets(session, [asset]))[0]


async def get_asset_model(session: AsyncSession, ctx: RequestContext, asset_id: str) -> Asset:
    return await _get_asset_or_404(session, require_school(ctx), asset_id)


async def create_asset(session: AsyncSession, ctx: RequestContext, data: AssetCreate) -> AssetRead:
    school_id = require_school(ctx)
    await _validate_active_category(session, school_id, data.category_id)
    code = data.asset_code.strip()
    if await repository.get_asset_by_code(session, school_id, code):
        raise ConflictError(
            "An asset with this code already exists.", code="ASSET_CODE_TAKEN"
        )
    asset = Asset(
        school_id=school_id,
        organization_id=ctx.organization_id,
        category_id=data.category_id,
        asset_code=code,
        name=data.name.strip(),
        serial_number=data.serial_number,
        condition=data.condition.value,
        acquired_on=data.acquired_on,
        description=data.description,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(asset)
    await session.flush()
    await audit(
        session,
        ctx,
        action="INVENTORY_ASSET_CREATED",
        entity_type="asset",
        entity_id=asset.id,
        summary=f"Asset {asset.asset_code} created",
        after=snapshot(asset, _ASSET_FIELDS),
    )
    return (await _present_assets(session, [asset]))[0]


async def update_asset(
    session: AsyncSession, ctx: RequestContext, asset: Asset, data: AssetUpdate
) -> Asset:
    if asset.version != data.version:
        raise StaleResourceError()
    if asset.archived_at is not None:
        raise ConflictError("This asset is archived and cannot be modified.", code="ASSET_ARCHIVED")
    payload = data.model_dump(exclude_unset=True, exclude={"version"})
    if "category_id" in payload:
        await _validate_active_category(session, asset.school_id, payload["category_id"])
    if payload.get("asset_code"):
        payload["asset_code"] = payload["asset_code"].strip()
        other = await repository.get_asset_by_code(session, asset.school_id, payload["asset_code"])
        if other is not None and other.id != asset.id:
            raise ConflictError(
                "An asset with this code already exists.", code="ASSET_CODE_TAKEN"
            )
    if payload.get("name"):
        payload["name"] = payload["name"].strip()
    if payload.get("condition") is not None:
        payload["condition"] = payload["condition"].value
    if payload.get("status") is not None:
        new_status = payload["status"].value
        if asset.status in _TERMINAL_ASSET_STATUSES and new_status != asset.status:
            raise ConflictError(
                "A disposed, retired or lost asset cannot return to service.",
                code="ASSET_STATUS_TERMINAL",
            )
        if (
            new_status in _TERMINAL_ASSET_STATUSES
            and new_status != asset.status
            and await repository.find_active_asset_assignment(
                session, asset.school_id, asset.id
            )
        ):
            raise ConflictError(
                "End the active assignment before retiring, disposing or marking an asset lost.",
                code="ASSET_HAS_ACTIVE_ASSIGNMENT",
            )
        payload["status"] = new_status
    before = snapshot(asset, _ASSET_FIELDS)
    for field, value in payload.items():
        setattr(asset, field, value)
    asset.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="INVENTORY_ASSET_UPDATED",
        entity_type="asset",
        entity_id=asset.id,
        summary=f"Asset {asset.asset_code} updated",
        before=before,
        after=snapshot(asset, _ASSET_FIELDS),
    )
    return asset


async def archive_asset(
    session: AsyncSession, ctx: RequestContext, asset: Asset, version: int
) -> Asset:
    if asset.version != version:
        raise StaleResourceError()
    if asset.archived_at is not None:
        raise ConflictError("This asset is already archived.", code="ASSET_ALREADY_ARCHIVED")
    if await repository.find_active_asset_assignment(session, asset.school_id, asset.id):
        raise ConflictError(
            "End the active assignment before archiving this asset.",
            code="ASSET_HAS_ACTIVE_ASSIGNMENT",
        )
    before = snapshot(asset, _ASSET_FIELDS)
    asset.archived_at = datetime.now(UTC)
    asset.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="INVENTORY_ASSET_ARCHIVED",
        entity_type="asset",
        entity_id=asset.id,
        summary=f"Asset {asset.asset_code} archived",
        before=before,
        after=snapshot(asset, _ASSET_FIELDS),
    )
    return asset


# ---------------------------------------------------------------------------
# Asset assignments
# ---------------------------------------------------------------------------
async def _present_asset_assignments(
    session: AsyncSession, rows: list[AssetAssignment]
) -> list[AssetAssignmentRead]:
    if not rows:
        return []
    school_id = rows[0].school_id
    asset_ids = {r.asset_id for r in rows}
    assets = {
        a.id: a
        for a in (
            await session.scalars(
                select(Asset).where(Asset.school_id == school_id, Asset.id.in_(asset_ids))
            )
        ).all()
    }
    locations = await _location_names(
        session, school_id, {r.location_id for r in rows if r.location_id}
    )
    employees = await _employee_names(
        session,
        school_id,
        {r.assigned_to_employee_id for r in rows if r.assigned_to_employee_id},
    )
    result = []
    for r in rows:
        asset = assets.get(r.asset_id)
        result.append(
            AssetAssignmentRead.model_validate(r).model_copy(
                update={
                    "asset_code": asset.asset_code if asset else None,
                    "asset_name": asset.name if asset else None,
                    "employee_name": employees.get(r.assigned_to_employee_id)
                    if r.assigned_to_employee_id
                    else None,
                    "location_name": locations.get(r.location_id) if r.location_id else None,
                }
            )
        )
    return result


async def list_asset_assignments(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    asset_id: str | None = None,
    status: str | None = None,
) -> CursorPage[AssetAssignmentRead]:
    school_id = require_school(ctx)
    page = await repository.list_asset_assignments(
        session, school_id, params, asset_id=asset_id, status=status
    )
    items = await _present_asset_assignments(session, page.items)
    return CursorPage[AssetAssignmentRead](
        items=items, next_cursor=page.next_cursor, has_more=page.has_more
    )


async def get_asset_assignment_model(
    session: AsyncSession, ctx: RequestContext, assignment_id: str
) -> AssetAssignment:
    school_id = require_school(ctx)
    assignment = await repository.get_asset_assignment(session, school_id, assignment_id)
    if assignment is None:
        raise NotFoundError(
            "The asset assignment was not found.", code="ASSET_ASSIGNMENT_NOT_FOUND"
        )
    return assignment


async def get_asset_assignment(
    session: AsyncSession, ctx: RequestContext, assignment_id: str
) -> AssetAssignmentRead:
    return (
        await _present_asset_assignments(
            session, [await get_asset_assignment_model(session, ctx, assignment_id)]
        )
    )[0]


async def create_asset_assignment(
    session: AsyncSession, ctx: RequestContext, data: AssetAssignmentCreate
) -> AssetAssignmentRead:
    school_id = require_school(ctx)
    if (data.assigned_to_employee_id is None) == (data.location_id is None):
        raise InvalidRequestError(
            "Provide exactly one of employee or location for an asset assignment.",
            code="ASSET_ASSIGNMENT_TARGET",
        )
    asset = await _get_asset_or_404(session, school_id, data.asset_id)
    if asset.archived_at is not None:
        raise ConflictError("This asset is archived.", code="ASSET_ARCHIVED")
    if asset.status != AssetStatus.ACTIVE.value:
        raise ConflictError(
            "Only an active asset can be assigned.", code="ASSET_NOT_ACTIVE"
        )
    if data.assigned_to_employee_id is not None:
        await _validate_active_employee(session, school_id, data.assigned_to_employee_id)
    if data.location_id is not None:
        await _validate_active_location(session, school_id, data.location_id)
    await advisory_lock(session, f"asset-assignment:{school_id}:{asset.id}")
    if await repository.find_active_asset_assignment(session, school_id, asset.id):
        raise ConflictError(
            "This asset already has an active assignment. End it first.",
            code="ASSET_ALREADY_ASSIGNED",
        )
    assignment = AssetAssignment(
        school_id=school_id,
        organization_id=ctx.organization_id,
        asset_id=asset.id,
        assigned_to_employee_id=data.assigned_to_employee_id,
        location_id=data.location_id,
        assigned_from=data.assigned_from,
        notes=data.notes,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(assignment)
    await session.flush()
    await audit(
        session,
        ctx,
        action="INVENTORY_ASSET_ASSIGNED",
        entity_type="asset_assignment",
        entity_id=assignment.id,
        summary=f"Asset {asset.asset_code} assigned",
        after=snapshot(assignment, _ASSET_ASSIGNMENT_FIELDS),
    )
    return (await _present_asset_assignments(session, [assignment]))[0]


async def end_asset_assignment(
    session: AsyncSession,
    ctx: RequestContext,
    assignment: AssetAssignment,
    data: AssetAssignmentEnd,
) -> AssetAssignmentRead:
    if assignment.version != data.version:
        raise StaleResourceError()
    if assignment.status != AssetAssignmentStatus.ACTIVE.value:
        raise ConflictError(
            "This asset assignment is already ended.", code="ASSET_ASSIGNMENT_ALREADY_ENDED"
        )
    if data.assigned_to < assignment.assigned_from:
        raise InvalidRequestError(
            "The end date cannot be before the start date.", code="INVALID_DATE_RANGE"
        )
    before = snapshot(assignment, _ASSET_ASSIGNMENT_FIELDS)
    assignment.assigned_to = data.assigned_to
    assignment.status = AssetAssignmentStatus.ENDED.value
    assignment.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="INVENTORY_ASSET_ASSIGNMENT_ENDED",
        entity_type="asset_assignment",
        entity_id=assignment.id,
        summary="Asset assignment ended",
        before=before,
        after=snapshot(assignment, _ASSET_ASSIGNMENT_FIELDS),
    )
    return (await _present_asset_assignments(session, [assignment]))[0]


# ---------------------------------------------------------------------------
# Asset events
# ---------------------------------------------------------------------------
async def _present_asset_events(
    session: AsyncSession, rows: list[AssetEvent]
) -> list[AssetEventRead]:
    if not rows:
        return []
    school_id = rows[0].school_id
    assets = {
        a.id: a
        for a in (
            await session.scalars(
                select(Asset).where(
                    Asset.school_id == school_id, Asset.id.in_({r.asset_id for r in rows})
                )
            )
        ).all()
    }
    return [
        AssetEventRead.model_validate(r).model_copy(
            update={
                "asset_code": assets[r.asset_id].asset_code if r.asset_id in assets else None,
                "asset_name": assets[r.asset_id].name if r.asset_id in assets else None,
            }
        )
        for r in rows
    ]


async def list_asset_events(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    asset_id: str | None = None,
    event_type: str | None = None,
) -> CursorPage[AssetEventRead]:
    school_id = require_school(ctx)
    page = await repository.list_asset_events(
        session, school_id, params, asset_id=asset_id, event_type=event_type
    )
    items = await _present_asset_events(session, page.items)
    return CursorPage[AssetEventRead](
        items=items, next_cursor=page.next_cursor, has_more=page.has_more
    )


async def get_asset_event(
    session: AsyncSession, ctx: RequestContext, event_id: str
) -> AssetEventRead:
    school_id = require_school(ctx)
    event = await repository.get_asset_event(session, school_id, event_id)
    if event is None:
        raise NotFoundError("The asset event was not found.", code="ASSET_EVENT_NOT_FOUND")
    return (await _present_asset_events(session, [event]))[0]


async def create_asset_event(
    session: AsyncSession, ctx: RequestContext, data: AssetEventCreate
) -> AssetEventRead:
    school_id = require_school(ctx)
    asset = await _get_asset_or_404(session, school_id, data.asset_id)
    if asset.archived_at is not None:
        raise ConflictError("This asset is archived.", code="ASSET_ARCHIVED")
    await advisory_lock(session, f"asset-lifecycle:{school_id}:{asset.id}")
    event_type = data.event_type.value
    await _validate_active_location(session, school_id, data.from_location_id)
    await _validate_active_location(session, school_id, data.to_location_id)
    condition_from = asset.condition
    condition_to = data.condition_to.value if data.condition_to else None
    old_status = asset.status

    if event_type == AssetEventType.CONDITION_CHANGE.value:
        if condition_to is None:
            raise InvalidRequestError(
                "A condition change event requires the new condition.",
                code="ASSET_CONDITION_REQUIRED",
            )
        asset.condition = condition_to
    elif condition_to is not None:
        raise InvalidRequestError(
            "Only a condition change event may set a condition.",
            code="ASSET_CONDITION_NOT_ALLOWED",
        )

    if event_type == AssetEventType.LOCATION_TRANSFER.value:
        if not data.to_location_id:
            raise InvalidRequestError(
                "A location transfer requires a destination location.",
                code="ASSET_TRANSFER_TARGET_REQUIRED",
            )
        if data.from_location_id and data.from_location_id == data.to_location_id:
            raise InvalidRequestError(
                "The source and destination locations must be different.",
                code="ASSET_TRANSFER_SAME_LOCATION",
            )
    elif data.to_location_id is not None:
        raise InvalidRequestError(
            "Only a location transfer may specify a destination location.",
            code="ASSET_TRANSFER_TARGET_NOT_ALLOWED",
        )

    terminal_targets = {
        AssetEventType.RETIRED.value: AssetStatus.RETIRED.value,
        AssetEventType.DISPOSED.value: AssetStatus.DISPOSED.value,
        AssetEventType.LOST.value: AssetStatus.LOST.value,
    }
    if event_type in terminal_targets:
        if asset.status in _TERMINAL_ASSET_STATUSES:
            raise ConflictError(
                "This asset already has a terminal status.", code="ASSET_STATUS_TERMINAL"
            )
        if await repository.find_active_asset_assignment(session, school_id, asset.id):
            raise ConflictError(
                "End the active asset assignment before this event.",
                code="ASSET_HAS_ACTIVE_ASSIGNMENT",
            )
        asset.status = terminal_targets[event_type]
    elif event_type == AssetEventType.MAINTENANCE.value:
        if asset.status in _TERMINAL_ASSET_STATUSES:
            raise ConflictError(
                "A retired, disposed or lost asset cannot go into maintenance.",
                code="ASSET_STATUS_TERMINAL",
            )
        if asset.status == AssetStatus.ACTIVE.value:
            asset.status = AssetStatus.IN_MAINTENANCE.value
    elif asset.status in _TERMINAL_ASSET_STATUSES and asset.status != old_status:
        raise ConflictError(
            "This asset has a terminal status.", code="ASSET_STATUS_TERMINAL"
        )

    event = AssetEvent(
        school_id=school_id,
        organization_id=ctx.organization_id,
        asset_id=asset.id,
        event_type=event_type,
        event_date=data.event_date,
        from_location_id=data.from_location_id,
        to_location_id=data.to_location_id,
        condition_from=condition_from if condition_to else None,
        condition_to=condition_to,
        notes=data.notes,
        created_by_id=ctx.user_id,
    )
    session.add(event)
    asset.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="INVENTORY_ASSET_EVENT_CREATED",
        entity_type="asset_event",
        entity_id=event.id,
        summary=f"Asset {asset.asset_code} event {event_type} recorded",
        after={
            **snapshot(event, _ASSET_EVENT_FIELDS),
            "asset_status_before": old_status,
            "asset_status_after": asset.status,
            "asset_condition_after": asset.condition,
        },
    )
    return (await _present_asset_events(session, [event]))[0]
