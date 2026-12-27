"""Inventory, stock movement, asset and asset-history routes."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status

from app.core.authz import require
from app.core.context import RequestContext
from app.core.pagination import CursorPage, CursorParams, OffsetPage, OffsetParams
from app.db.session import SessionDep
from app.modules.operations.enums import (
    AssetAssignmentStatus,
    AssetCondition,
    AssetEventType,
    AssetStatus,
    EntityStatus,
    StockMovementType,
)
from app.modules.operations.inventory import service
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
    CategoryRead,
    CategoryUpdate,
    ItemCreate,
    ItemRead,
    ItemUpdate,
    LocationCreate,
    LocationRead,
    LocationUpdate,
    MovementResult,
    StockBalanceRead,
    StockMovementCreate,
    StockMovementRead,
    VersionedAction,
)
from app.modules.operations.permissions import (
    P_ASSET_ARCHIVE,
    P_ASSET_ASSIGNMENT_CREATE,
    P_ASSET_ASSIGNMENT_END,
    P_ASSET_ASSIGNMENT_LIST,
    P_ASSET_ASSIGNMENT_READ,
    P_ASSET_CREATE,
    P_ASSET_EVENT_CREATE,
    P_ASSET_EVENT_LIST,
    P_ASSET_EVENT_READ,
    P_ASSET_LIST,
    P_ASSET_READ,
    P_ASSET_UPDATE,
    P_INVENTORY_CATEGORY_ARCHIVE,
    P_INVENTORY_CATEGORY_CREATE,
    P_INVENTORY_CATEGORY_LIST,
    P_INVENTORY_CATEGORY_READ,
    P_INVENTORY_CATEGORY_UPDATE,
    P_INVENTORY_ITEM_ARCHIVE,
    P_INVENTORY_ITEM_CREATE,
    P_INVENTORY_ITEM_LIST,
    P_INVENTORY_ITEM_READ,
    P_INVENTORY_ITEM_UPDATE,
    P_INVENTORY_LOCATION_ARCHIVE,
    P_INVENTORY_LOCATION_CREATE,
    P_INVENTORY_LOCATION_LIST,
    P_INVENTORY_LOCATION_READ,
    P_INVENTORY_LOCATION_UPDATE,
    P_STOCK_MOVEMENT_CREATE,
    P_STOCK_MOVEMENT_LIST,
    P_STOCK_MOVEMENT_READ,
)

router = APIRouter(prefix="/inventory", tags=["operations-inventory"])


# --- Categories -------------------------------------------------------------
@router.get("/categories", response_model=CursorPage[CategoryRead])
async def list_categories(
    params: CursorParams = Depends(),
    search: str | None = Query(default=None),
    status_filter: EntityStatus | None = Query(default=None, alias="status"),
    include_archived: bool = Query(default=False),
    ctx: RequestContext = Depends(require(P_INVENTORY_CATEGORY_LIST)),
    session: SessionDep = None,
):
    return await service.list_categories(
        session,
        ctx,
        params,
        search=search,
        status=status_filter.value if status_filter else None,
        include_archived=include_archived,
    )


@router.get("/categories/{category_id}", response_model=CategoryRead)
async def get_category(
    category_id: str,
    ctx: RequestContext = Depends(require(P_INVENTORY_CATEGORY_READ)),
    session: SessionDep = None,
):
    return await service.get_category(session, ctx, category_id)


@router.post("/categories", response_model=CategoryRead, status_code=status.HTTP_201_CREATED)
async def create_category(
    data: CategoryCreate,
    ctx: RequestContext = Depends(require(P_INVENTORY_CATEGORY_CREATE)),
    session: SessionDep = None,
):
    return await service.create_category(session, ctx, data)


@router.patch("/categories/{category_id}", response_model=CategoryRead)
async def update_category(
    category_id: str,
    data: CategoryUpdate,
    ctx: RequestContext = Depends(require(P_INVENTORY_CATEGORY_UPDATE)),
    session: SessionDep = None,
):
    category = await service.get_category(session, ctx, category_id)
    return await service.update_category(session, ctx, category, data)


@router.post("/categories/{category_id}/archive", response_model=CategoryRead)
async def archive_category(
    category_id: str,
    data: VersionedAction,
    ctx: RequestContext = Depends(require(P_INVENTORY_CATEGORY_ARCHIVE)),
    session: SessionDep = None,
):
    category = await service.get_category(session, ctx, category_id)
    return await service.archive_category(session, ctx, category, data.version)


# --- Locations --------------------------------------------------------------
@router.get("/locations", response_model=CursorPage[LocationRead])
async def list_locations(
    params: CursorParams = Depends(),
    search: str | None = Query(default=None),
    status_filter: EntityStatus | None = Query(default=None, alias="status"),
    include_archived: bool = Query(default=False),
    ctx: RequestContext = Depends(require(P_INVENTORY_LOCATION_LIST)),
    session: SessionDep = None,
):
    return await service.list_locations(
        session,
        ctx,
        params,
        search=search,
        status=status_filter.value if status_filter else None,
        include_archived=include_archived,
    )


@router.get("/locations/{location_id}", response_model=LocationRead)
async def get_location(
    location_id: str,
    ctx: RequestContext = Depends(require(P_INVENTORY_LOCATION_READ)),
    session: SessionDep = None,
):
    return await service.get_location(session, ctx, location_id)


@router.post("/locations", response_model=LocationRead, status_code=status.HTTP_201_CREATED)
async def create_location(
    data: LocationCreate,
    ctx: RequestContext = Depends(require(P_INVENTORY_LOCATION_CREATE)),
    session: SessionDep = None,
):
    return await service.create_location(session, ctx, data)


@router.patch("/locations/{location_id}", response_model=LocationRead)
async def update_location(
    location_id: str,
    data: LocationUpdate,
    ctx: RequestContext = Depends(require(P_INVENTORY_LOCATION_UPDATE)),
    session: SessionDep = None,
):
    location = await service.get_location(session, ctx, location_id)
    return await service.update_location(session, ctx, location, data)


@router.post("/locations/{location_id}/archive", response_model=LocationRead)
async def archive_location(
    location_id: str,
    data: VersionedAction,
    ctx: RequestContext = Depends(require(P_INVENTORY_LOCATION_ARCHIVE)),
    session: SessionDep = None,
):
    location = await service.get_location(session, ctx, location_id)
    return await service.archive_location(session, ctx, location, data.version)


# --- Items and stock --------------------------------------------------------
@router.get("/items", response_model=CursorPage[ItemRead])
async def list_items(
    params: CursorParams = Depends(),
    category_id: str | None = Query(default=None),
    search: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    include_archived: bool = Query(default=False),
    ctx: RequestContext = Depends(require(P_INVENTORY_ITEM_LIST)),
    session: SessionDep = None,
):
    return await service.list_items(
        session,
        ctx,
        params,
        category_id=category_id,
        search=search,
        status=status_filter,
        include_archived=include_archived,
    )


@router.get("/items/{item_id}", response_model=ItemRead)
async def get_item(
    item_id: str,
    ctx: RequestContext = Depends(require(P_INVENTORY_ITEM_READ)),
    session: SessionDep = None,
):
    return await service.get_item(session, ctx, item_id)


@router.post("/items", response_model=ItemRead, status_code=status.HTTP_201_CREATED)
async def create_item(
    data: ItemCreate,
    ctx: RequestContext = Depends(require(P_INVENTORY_ITEM_CREATE)),
    session: SessionDep = None,
):
    return await service.create_item(session, ctx, data)


@router.patch("/items/{item_id}", response_model=ItemRead)
async def update_item(
    item_id: str,
    data: ItemUpdate,
    ctx: RequestContext = Depends(require(P_INVENTORY_ITEM_UPDATE)),
    session: SessionDep = None,
):
    item = await service.get_item_model(session, ctx, item_id)
    updated = await service.update_item(session, ctx, item, data)
    return await service.get_item(session, ctx, updated.id)


@router.post("/items/{item_id}/archive", response_model=ItemRead)
async def archive_item(
    item_id: str,
    data: VersionedAction,
    ctx: RequestContext = Depends(require(P_INVENTORY_ITEM_ARCHIVE)),
    session: SessionDep = None,
):
    item = await service.get_item_model(session, ctx, item_id)
    archived = await service.archive_item(session, ctx, item, data.version)
    return await service.get_item(session, ctx, archived.id)


@router.get("/stock-movements", response_model=CursorPage[StockMovementRead])
async def list_movements(
    params: CursorParams = Depends(),
    item_id: str | None = Query(default=None),
    location_id: str | None = Query(default=None),
    movement_type: StockMovementType | None = Query(default=None),
    ctx: RequestContext = Depends(require(P_STOCK_MOVEMENT_LIST)),
    session: SessionDep = None,
):
    return await service.list_movements(
        session,
        ctx,
        params,
        item_id=item_id,
        location_id=location_id,
        movement_type=movement_type.value if movement_type else None,
    )


@router.get("/stock-movements/{movement_id}", response_model=StockMovementRead)
async def get_movement(
    movement_id: str,
    ctx: RequestContext = Depends(require(P_STOCK_MOVEMENT_READ)),
    session: SessionDep = None,
):
    return await service.get_movement(session, ctx, movement_id)


@router.post(
    "/stock-movements", response_model=MovementResult, status_code=status.HTTP_201_CREATED
)
async def create_movement(
    data: StockMovementCreate,
    ctx: RequestContext = Depends(require(P_STOCK_MOVEMENT_CREATE)),
    session: SessionDep = None,
):
    return await service.create_stock_movement(session, ctx, data)


@router.get("/balances", response_model=OffsetPage[StockBalanceRead])
async def list_balances(
    params: OffsetParams = Depends(),
    item_id: str | None = Query(default=None),
    location_id: str | None = Query(default=None),
    low_stock_only: bool = Query(default=False),
    ctx: RequestContext = Depends(require(P_STOCK_MOVEMENT_LIST)),
    session: SessionDep = None,
):
    return await service.list_balances(
        session,
        ctx,
        params,
        item_id=item_id,
        location_id=location_id,
        low_stock_only=low_stock_only,
    )


# --- Assets -----------------------------------------------------------------
@router.get("/assets", response_model=CursorPage[AssetRead])
async def list_assets(
    params: CursorParams = Depends(),
    category_id: str | None = Query(default=None),
    status_filter: AssetStatus | None = Query(default=None, alias="status"),
    condition_filter: AssetCondition | None = Query(default=None, alias="condition"),
    search: str | None = Query(default=None),
    include_archived: bool = Query(default=False),
    ctx: RequestContext = Depends(require(P_ASSET_LIST)),
    session: SessionDep = None,
):
    return await service.list_assets(
        session,
        ctx,
        params,
        category_id=category_id,
        status=status_filter.value if status_filter else None,
        condition=condition_filter.value if condition_filter else None,
        search=search,
        include_archived=include_archived,
    )


@router.get("/assets/{asset_id}", response_model=AssetRead)
async def get_asset(
    asset_id: str,
    ctx: RequestContext = Depends(require(P_ASSET_READ)),
    session: SessionDep = None,
):
    return await service.get_asset(session, ctx, asset_id)


@router.post("/assets", response_model=AssetRead, status_code=status.HTTP_201_CREATED)
async def create_asset(
    data: AssetCreate,
    ctx: RequestContext = Depends(require(P_ASSET_CREATE)),
    session: SessionDep = None,
):
    return await service.create_asset(session, ctx, data)


@router.patch("/assets/{asset_id}", response_model=AssetRead)
async def update_asset(
    asset_id: str,
    data: AssetUpdate,
    ctx: RequestContext = Depends(require(P_ASSET_UPDATE)),
    session: SessionDep = None,
):
    asset = await service.get_asset_model(session, ctx, asset_id)
    updated = await service.update_asset(session, ctx, asset, data)
    return await service.get_asset(session, ctx, updated.id)


@router.post("/assets/{asset_id}/archive", response_model=AssetRead)
async def archive_asset(
    asset_id: str,
    data: VersionedAction,
    ctx: RequestContext = Depends(require(P_ASSET_ARCHIVE)),
    session: SessionDep = None,
):
    asset = await service.get_asset_model(session, ctx, asset_id)
    archived = await service.archive_asset(session, ctx, asset, data.version)
    return await service.get_asset(session, ctx, archived.id)


# --- Asset assignments ------------------------------------------------------
@router.get("/asset-assignments", response_model=CursorPage[AssetAssignmentRead])
async def list_asset_assignments(
    params: CursorParams = Depends(),
    asset_id: str | None = Query(default=None),
    status_filter: AssetAssignmentStatus | None = Query(default=None, alias="status"),
    ctx: RequestContext = Depends(require(P_ASSET_ASSIGNMENT_LIST)),
    session: SessionDep = None,
):
    return await service.list_asset_assignments(
        session,
        ctx,
        params,
        asset_id=asset_id,
        status=status_filter.value if status_filter else None,
    )


@router.get("/asset-assignments/{assignment_id}", response_model=AssetAssignmentRead)
async def get_asset_assignment(
    assignment_id: str,
    ctx: RequestContext = Depends(require(P_ASSET_ASSIGNMENT_READ)),
    session: SessionDep = None,
):
    return await service.get_asset_assignment(session, ctx, assignment_id)


@router.post(
    "/asset-assignments",
    response_model=AssetAssignmentRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_asset_assignment(
    data: AssetAssignmentCreate,
    ctx: RequestContext = Depends(require(P_ASSET_ASSIGNMENT_CREATE)),
    session: SessionDep = None,
):
    return await service.create_asset_assignment(session, ctx, data)


@router.post(
    "/asset-assignments/{assignment_id}/end", response_model=AssetAssignmentRead
)
async def end_asset_assignment(
    assignment_id: str,
    data: AssetAssignmentEnd,
    ctx: RequestContext = Depends(require(P_ASSET_ASSIGNMENT_END)),
    session: SessionDep = None,
):
    assignment = await service.get_asset_assignment_model(session, ctx, assignment_id)
    return await service.end_asset_assignment(session, ctx, assignment, data)


# --- Asset events -----------------------------------------------------------
@router.get("/asset-events", response_model=CursorPage[AssetEventRead])
async def list_asset_events(
    params: CursorParams = Depends(),
    asset_id: str | None = Query(default=None),
    event_type: AssetEventType | None = Query(default=None),
    ctx: RequestContext = Depends(require(P_ASSET_EVENT_LIST)),
    session: SessionDep = None,
):
    return await service.list_asset_events(
        session,
        ctx,
        params,
        asset_id=asset_id,
        event_type=event_type.value if event_type else None,
    )


@router.get("/asset-events/{event_id}", response_model=AssetEventRead)
async def get_asset_event(
    event_id: str,
    ctx: RequestContext = Depends(require(P_ASSET_EVENT_READ)),
    session: SessionDep = None,
):
    return await service.get_asset_event(session, ctx, event_id)


@router.post("/asset-events", response_model=AssetEventRead, status_code=status.HTTP_201_CREATED)
async def create_asset_event(
    data: AssetEventCreate,
    ctx: RequestContext = Depends(require(P_ASSET_EVENT_CREATE)),
    session: SessionDep = None,
):
    return await service.create_asset_event(session, ctx, data)
