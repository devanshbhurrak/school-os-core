"""Tenant-scoped inventory and asset data access."""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import CursorPage, CursorParams, OffsetPage, OffsetParams
from app.db.repository import paginate_cursor
from app.modules.operations.enums import (
    AssetAssignmentStatus,
    EntityStatus,
    StockDirection,
)
from app.modules.operations.inventory.models import (
    Asset,
    AssetAssignment,
    AssetEvent,
    InventoryCategory,
    InventoryItem,
    InventoryLocation,
    InventoryStockMovement,
)


def _like(value: str) -> str:
    return f"%{value.strip().lower()}%"


def _signed_quantity():
    return case(
        (InventoryStockMovement.direction == StockDirection.IN.value, InventoryStockMovement.quantity),
        else_=-InventoryStockMovement.quantity,
    )


# --- Categories -------------------------------------------------------------
async def get_category(
    session: AsyncSession, school_id: str, category_id: str
) -> InventoryCategory | None:
    stmt = select(InventoryCategory).where(
        InventoryCategory.id == category_id,
        InventoryCategory.school_id == school_id,
        InventoryCategory.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def get_category_by_code(
    session: AsyncSession, school_id: str, code: str
) -> InventoryCategory | None:
    stmt = select(InventoryCategory).where(
        InventoryCategory.school_id == school_id,
        func.lower(InventoryCategory.code) == code.strip().lower(),
        InventoryCategory.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def list_categories(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    search: str | None = None,
    status: str | None = None,
    include_archived: bool = False,
) -> CursorPage[InventoryCategory]:
    stmt = select(InventoryCategory).where(
        InventoryCategory.school_id == school_id,
        InventoryCategory.deleted_at.is_(None),
    )
    if status:
        stmt = stmt.where(InventoryCategory.status == status)
    elif not include_archived:
        stmt = stmt.where(InventoryCategory.status != EntityStatus.ARCHIVED.value)
    if search:
        pattern = _like(search)
        stmt = stmt.where(
            or_(
                func.lower(InventoryCategory.name).like(pattern),
                func.lower(InventoryCategory.code).like(pattern),
            )
        )
    return await paginate_cursor(session, stmt, params, model=InventoryCategory)


# --- Locations --------------------------------------------------------------
async def get_location(
    session: AsyncSession, school_id: str, location_id: str
) -> InventoryLocation | None:
    stmt = select(InventoryLocation).where(
        InventoryLocation.id == location_id,
        InventoryLocation.school_id == school_id,
        InventoryLocation.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def get_location_by_code(
    session: AsyncSession, school_id: str, code: str
) -> InventoryLocation | None:
    stmt = select(InventoryLocation).where(
        InventoryLocation.school_id == school_id,
        func.lower(InventoryLocation.code) == code.strip().lower(),
        InventoryLocation.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def list_locations(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    search: str | None = None,
    status: str | None = None,
    include_archived: bool = False,
) -> CursorPage[InventoryLocation]:
    stmt = select(InventoryLocation).where(
        InventoryLocation.school_id == school_id,
        InventoryLocation.deleted_at.is_(None),
    )
    if status:
        stmt = stmt.where(InventoryLocation.status == status)
    elif not include_archived:
        stmt = stmt.where(InventoryLocation.status != EntityStatus.ARCHIVED.value)
    if search:
        pattern = _like(search)
        stmt = stmt.where(
            or_(
                func.lower(InventoryLocation.name).like(pattern),
                func.lower(InventoryLocation.code).like(pattern),
            )
        )
    return await paginate_cursor(session, stmt, params, model=InventoryLocation)


# --- Items ------------------------------------------------------------------
async def get_item(session: AsyncSession, school_id: str, item_id: str) -> InventoryItem | None:
    stmt = select(InventoryItem).where(
        InventoryItem.id == item_id,
        InventoryItem.school_id == school_id,
        InventoryItem.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def get_item_by_code(
    session: AsyncSession, school_id: str, code: str
) -> InventoryItem | None:
    stmt = select(InventoryItem).where(
        InventoryItem.school_id == school_id,
        func.lower(InventoryItem.code) == code.strip().lower(),
        InventoryItem.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def list_items(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    category_id: str | None = None,
    search: str | None = None,
    status: str | None = None,
    include_archived: bool = False,
) -> CursorPage[InventoryItem]:
    stmt = select(InventoryItem).where(
        InventoryItem.school_id == school_id,
        InventoryItem.deleted_at.is_(None),
    )
    if category_id:
        stmt = stmt.where(InventoryItem.category_id == category_id)
    if status:
        stmt = stmt.where(InventoryItem.status == status)
    elif not include_archived:
        stmt = stmt.where(InventoryItem.status != EntityStatus.ARCHIVED.value)
    if search:
        pattern = _like(search)
        stmt = stmt.where(
            or_(
                func.lower(InventoryItem.name).like(pattern),
                func.lower(InventoryItem.code).like(pattern),
            )
        )
    return await paginate_cursor(session, stmt, params, model=InventoryItem)


async def count_active_items_in_category(
    session: AsyncSession, school_id: str, category_id: str
) -> int:
    stmt = select(func.count()).select_from(InventoryItem).where(
        InventoryItem.school_id == school_id,
        InventoryItem.category_id == category_id,
        InventoryItem.deleted_at.is_(None),
        InventoryItem.status != EntityStatus.ARCHIVED.value,
    )
    return int((await session.scalar(stmt)) or 0)


async def item_total_stock(
    session: AsyncSession, school_id: str, item_ids: set[str]
) -> dict[str, Decimal]:
    if not item_ids:
        return {}
    rows = (
        await session.execute(
            select(InventoryStockMovement.item_id, func.coalesce(func.sum(_signed_quantity()), 0))
            .where(
                InventoryStockMovement.school_id == school_id,
                InventoryStockMovement.item_id.in_(item_ids),
            )
            .group_by(InventoryStockMovement.item_id)
        )
    ).all()
    return {item_id: Decimal(total) for item_id, total in rows}


async def stock_at_location(
    session: AsyncSession, school_id: str, item_id: str, location_id: str
) -> Decimal:
    value = await session.scalar(
        select(func.coalesce(func.sum(_signed_quantity()), 0)).where(
            InventoryStockMovement.school_id == school_id,
            InventoryStockMovement.item_id == item_id,
            InventoryStockMovement.location_id == location_id,
        )
    )
    return Decimal(value or 0)


async def list_movements(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    item_id: str | None = None,
    location_id: str | None = None,
    movement_type: str | None = None,
    idempotency_key: str | None = None,
) -> CursorPage[InventoryStockMovement]:
    stmt = select(InventoryStockMovement).where(
        InventoryStockMovement.school_id == school_id
    )
    if item_id:
        stmt = stmt.where(InventoryStockMovement.item_id == item_id)
    if location_id:
        stmt = stmt.where(InventoryStockMovement.location_id == location_id)
    if movement_type:
        stmt = stmt.where(InventoryStockMovement.movement_type == movement_type)
    if idempotency_key:
        stmt = stmt.where(InventoryStockMovement.idempotency_key == idempotency_key)
    return await paginate_cursor(session, stmt, params, model=InventoryStockMovement)


async def get_movement(
    session: AsyncSession, school_id: str, movement_id: str
) -> InventoryStockMovement | None:
    stmt = select(InventoryStockMovement).where(
        InventoryStockMovement.id == movement_id,
        InventoryStockMovement.school_id == school_id,
    )
    return (await session.scalars(stmt)).first()


async def movement_by_idempotency_key(
    session: AsyncSession, school_id: str, key: str
) -> InventoryStockMovement | None:
    stmt = select(InventoryStockMovement).where(
        InventoryStockMovement.school_id == school_id,
        InventoryStockMovement.idempotency_key == key,
    )
    return (await session.scalars(stmt)).first()


async def movements_by_transfer_group(
    session: AsyncSession, school_id: str, group_id: str
) -> list[InventoryStockMovement]:
    stmt = (
        select(InventoryStockMovement)
        .where(
            InventoryStockMovement.school_id == school_id,
            InventoryStockMovement.transfer_group_id == group_id,
        )
        .order_by(InventoryStockMovement.created_at.asc(), InventoryStockMovement.id.asc())
    )
    return list((await session.scalars(stmt)).all())


async def balances(
    session: AsyncSession,
    school_id: str,
    params: OffsetParams,
    *,
    item_id: str | None = None,
    location_id: str | None = None,
    low_stock_only: bool = False,
) -> OffsetPage[dict]:
    total_expr = func.sum(_signed_quantity()).label("quantity")
    item_totals = (
        select(
            InventoryStockMovement.item_id.label("item_id"),
            func.sum(_signed_quantity()).label("total_stock"),
        )
        .where(InventoryStockMovement.school_id == school_id)
        .group_by(InventoryStockMovement.item_id)
        .subquery()
    )
    stmt = (
        select(
            InventoryStockMovement.item_id.label("item_id"),
            InventoryItem.code.label("item_code"),
            InventoryItem.name.label("item_name"),
            InventoryItem.unit.label("unit"),
            InventoryItem.minimum_stock.label("minimum_stock"),
            InventoryStockMovement.location_id.label("location_id"),
            InventoryLocation.code.label("location_code"),
            InventoryLocation.name.label("location_name"),
            total_expr,
        )
        .join(InventoryItem, InventoryItem.id == InventoryStockMovement.item_id)
        .join(InventoryLocation, InventoryLocation.id == InventoryStockMovement.location_id)
        .outerjoin(item_totals, item_totals.c.item_id == InventoryStockMovement.item_id)
        .where(InventoryStockMovement.school_id == school_id)
        .group_by(
            InventoryStockMovement.item_id,
            InventoryItem.code,
            InventoryItem.name,
            InventoryItem.unit,
            InventoryItem.minimum_stock,
            InventoryStockMovement.location_id,
            InventoryLocation.code,
            InventoryLocation.name,
            item_totals.c.total_stock,
        )
    )
    if item_id:
        stmt = stmt.where(InventoryStockMovement.item_id == item_id)
    if location_id:
        stmt = stmt.where(InventoryStockMovement.location_id == location_id)
    if low_stock_only:
        stmt = stmt.having(item_totals.c.total_stock < InventoryItem.minimum_stock)

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = int((await session.scalar(count_stmt)) or 0)
    rows = (
        await session.execute(
            stmt.order_by(InventoryItem.name.asc(), InventoryLocation.name.asc())
            .limit(params.page_size)
            .offset(params.offset)
        )
    ).all()
    items = [
        {
            "item_id": row.item_id,
            "item_code": row.item_code,
            "item_name": row.item_name,
            "unit": row.unit,
            "location_id": row.location_id,
            "location_code": row.location_code,
            "location_name": row.location_name,
            "quantity": Decimal(row.quantity),
            "minimum_stock": Decimal(row.minimum_stock),
        }
        for row in rows
    ]
    return OffsetPage[dict](
        items=items, total=total, page=params.page, page_size=params.page_size
    )


# --- Assets -----------------------------------------------------------------
async def get_asset(session: AsyncSession, school_id: str, asset_id: str) -> Asset | None:
    stmt = select(Asset).where(
        Asset.id == asset_id,
        Asset.school_id == school_id,
        Asset.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def get_asset_by_code(
    session: AsyncSession, school_id: str, asset_code: str
) -> Asset | None:
    stmt = select(Asset).where(
        Asset.school_id == school_id,
        func.lower(Asset.asset_code) == asset_code.strip().lower(),
        Asset.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def list_assets(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    category_id: str | None = None,
    status: str | None = None,
    condition: str | None = None,
    search: str | None = None,
    include_archived: bool = False,
) -> CursorPage[Asset]:
    stmt = select(Asset).where(
        Asset.school_id == school_id,
        Asset.deleted_at.is_(None),
    )
    if category_id:
        stmt = stmt.where(Asset.category_id == category_id)
    if status:
        stmt = stmt.where(Asset.status == status)
    if condition:
        stmt = stmt.where(Asset.condition == condition)
    if not include_archived:
        stmt = stmt.where(Asset.archived_at.is_(None))
    if search:
        pattern = _like(search)
        stmt = stmt.where(
            or_(
                func.lower(Asset.name).like(pattern),
                func.lower(Asset.asset_code).like(pattern),
                func.lower(func.coalesce(Asset.serial_number, "")).like(pattern),
            )
        )
    return await paginate_cursor(session, stmt, params, model=Asset)


async def count_active_assets_in_category(
    session: AsyncSession, school_id: str, category_id: str
) -> int:
    stmt = select(func.count()).select_from(Asset).where(
        Asset.school_id == school_id,
        Asset.category_id == category_id,
        Asset.deleted_at.is_(None),
        Asset.archived_at.is_(None),
    )
    return int((await session.scalar(stmt)) or 0)


async def get_asset_assignment(
    session: AsyncSession, school_id: str, assignment_id: str
) -> AssetAssignment | None:
    stmt = select(AssetAssignment).where(
        AssetAssignment.id == assignment_id,
        AssetAssignment.school_id == school_id,
    )
    return (await session.scalars(stmt)).first()


async def find_active_asset_assignment(
    session: AsyncSession, school_id: str, asset_id: str
) -> AssetAssignment | None:
    stmt = select(AssetAssignment).where(
        AssetAssignment.school_id == school_id,
        AssetAssignment.asset_id == asset_id,
        AssetAssignment.status == AssetAssignmentStatus.ACTIVE.value,
    )
    return (await session.scalars(stmt)).first()


async def list_active_asset_assignments(
    session: AsyncSession, school_id: str, asset_ids: set[str]
) -> dict[str, AssetAssignment]:
    if not asset_ids:
        return {}
    stmt = select(AssetAssignment).where(
        AssetAssignment.school_id == school_id,
        AssetAssignment.asset_id.in_(asset_ids),
        AssetAssignment.status == AssetAssignmentStatus.ACTIVE.value,
    )
    return {a.asset_id: a for a in (await session.scalars(stmt)).all()}


async def count_active_location_assignments(
    session: AsyncSession, school_id: str, location_id: str
) -> int:
    stmt = select(func.count()).select_from(AssetAssignment).where(
        AssetAssignment.school_id == school_id,
        AssetAssignment.location_id == location_id,
        AssetAssignment.status == AssetAssignmentStatus.ACTIVE.value,
    )
    return int((await session.scalar(stmt)) or 0)


async def list_asset_assignments(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    asset_id: str | None = None,
    status: str | None = None,
) -> CursorPage[AssetAssignment]:
    stmt = select(AssetAssignment).where(AssetAssignment.school_id == school_id)
    if asset_id:
        stmt = stmt.where(AssetAssignment.asset_id == asset_id)
    if status:
        stmt = stmt.where(AssetAssignment.status == status)
    return await paginate_cursor(session, stmt, params, model=AssetAssignment)


async def get_asset_event(
    session: AsyncSession, school_id: str, event_id: str
) -> AssetEvent | None:
    stmt = select(AssetEvent).where(
        AssetEvent.id == event_id,
        AssetEvent.school_id == school_id,
    )
    return (await session.scalars(stmt)).first()


async def list_asset_events(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    asset_id: str | None = None,
    event_type: str | None = None,
) -> CursorPage[AssetEvent]:
    stmt = select(AssetEvent).where(AssetEvent.school_id == school_id)
    if asset_id:
        stmt = stmt.where(AssetEvent.asset_id == asset_id)
    if event_type:
        stmt = stmt.where(AssetEvent.event_type == event_type)
    return await paginate_cursor(session, stmt, params, model=AssetEvent)
