"""Platform operations oversight routes — read-only aggregates, never personal data.

Platform administrators do not receive individual student transport details,
borrowing histories, hostel records or stock data through these routes. They see
aggregate operational health for a school they explicitly selected.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import case, func, select

from app.core.authz import require
from app.core.context import RequestContext
from app.core.errors import NotFoundError
from app.db.session import SessionDep
from app.modules.hr.common import school_local_today
from app.modules.operations.enums import (
    AllocationStatus,
    AssignmentStatus,
    BedStatus,
    CopyStatus,
    EntityStatus,
    LoanStatus,
    ReservationStatus,
    StockDirection,
    VehicleStatus,
)
from app.modules.operations.hostel.models import Hostel, HostelAllocation, HostelBed, HostelRoom
from app.modules.operations.inventory.models import (
    Asset,
    InventoryItem,
    InventoryLocation,
    InventoryStockMovement,
)
from app.modules.operations.library.models import (
    LibraryBook,
    LibraryCopy,
    LibraryLoan,
    LibraryReservation,
)
from app.modules.operations.transport.models import (
    StudentTransportAssignment,
    TransportRoute,
    TransportRouteAssignment,
    TransportStop,
    Vehicle,
)
from app.modules.platform_.operations.permissions import P_PLATFORM_OPERATIONS_READ
from app.modules.platform_.operations.schemas import (
    HostelSummary,
    InventorySummary,
    LibrarySummary,
    SchoolOperationsSummary,
    TransportSummary,
)

router = APIRouter(prefix="/platform/operations", tags=["platform"])

_signed = case(
    (InventoryStockMovement.direction == StockDirection.IN.value, InventoryStockMovement.quantity),
    else_=-InventoryStockMovement.quantity,
)


async def _scalar(session, stmt) -> int:
    return int((await session.scalar(stmt)) or 0)


async def _school_summary(session, school_id: str) -> SchoolOperationsSummary:
    routes_total = await _scalar(
        session,
        select(func.count()).select_from(TransportRoute).where(
            TransportRoute.school_id == school_id, TransportRoute.deleted_at.is_(None)
        ),
    )
    routes_active = await _scalar(
        session,
        select(func.count()).select_from(TransportRoute).where(
            TransportRoute.school_id == school_id,
            TransportRoute.deleted_at.is_(None),
            TransportRoute.status == EntityStatus.ACTIVE.value,
        ),
    )
    stops_total = await _scalar(
        session,
        select(func.count()).select_from(TransportStop).where(
            TransportStop.school_id == school_id,
            TransportStop.deleted_at.is_(None),
            TransportStop.status != EntityStatus.ARCHIVED.value,
        ),
    )
    vehicles_total = await _scalar(
        session,
        select(func.count()).select_from(Vehicle).where(
            Vehicle.school_id == school_id,
            Vehicle.deleted_at.is_(None),
            Vehicle.archived_at.is_(None),
        ),
    )
    vehicles_active = await _scalar(
        session,
        select(func.count()).select_from(Vehicle).where(
            Vehicle.school_id == school_id,
            Vehicle.deleted_at.is_(None),
            Vehicle.archived_at.is_(None),
            Vehicle.status == VehicleStatus.ACTIVE.value,
        ),
    )
    active_route_assignments = await _scalar(
        session,
        select(func.count()).select_from(TransportRouteAssignment).where(
            TransportRouteAssignment.school_id == school_id,
            TransportRouteAssignment.status == AssignmentStatus.ACTIVE.value,
        ),
    )
    active_student_assignments = await _scalar(
        session,
        select(func.count()).select_from(StudentTransportAssignment).where(
            StudentTransportAssignment.school_id == school_id,
            StudentTransportAssignment.status == AssignmentStatus.ACTIVE.value,
        ),
    )

    today = await school_local_today(session, school_id)
    books_total = await _scalar(
        session,
        select(func.count()).select_from(LibraryBook).where(
            LibraryBook.school_id == school_id,
            LibraryBook.deleted_at.is_(None),
            LibraryBook.status != EntityStatus.ARCHIVED.value,
        ),
    )
    copies_total = await _scalar(
        session,
        select(func.count()).select_from(LibraryCopy).where(
            LibraryCopy.school_id == school_id,
            LibraryCopy.deleted_at.is_(None),
            LibraryCopy.archived_at.is_(None),
        ),
    )
    copies_available = await _scalar(
        session,
        select(func.count()).select_from(LibraryCopy).where(
            LibraryCopy.school_id == school_id,
            LibraryCopy.deleted_at.is_(None),
            LibraryCopy.archived_at.is_(None),
            LibraryCopy.status == CopyStatus.AVAILABLE.value,
        ),
    )
    active_loans = await _scalar(
        session,
        select(func.count()).select_from(LibraryLoan).where(
            LibraryLoan.school_id == school_id,
            LibraryLoan.status == LoanStatus.ACTIVE.value,
        ),
    )
    overdue_loans = await _scalar(
        session,
        select(func.count()).select_from(LibraryLoan).where(
            LibraryLoan.school_id == school_id,
            LibraryLoan.status == LoanStatus.ACTIVE.value,
            LibraryLoan.due_on < today,
        ),
    )
    pending_reservations = await _scalar(
        session,
        select(func.count()).select_from(LibraryReservation).where(
            LibraryReservation.school_id == school_id,
            LibraryReservation.status == ReservationStatus.PENDING.value,
        ),
    )

    items_total = await _scalar(
        session,
        select(func.count()).select_from(InventoryItem).where(
            InventoryItem.school_id == school_id,
            InventoryItem.deleted_at.is_(None),
            InventoryItem.status != EntityStatus.ARCHIVED.value,
        ),
    )
    locations_total = await _scalar(
        session,
        select(func.count()).select_from(InventoryLocation).where(
            InventoryLocation.school_id == school_id,
            InventoryLocation.deleted_at.is_(None),
            InventoryLocation.status != EntityStatus.ARCHIVED.value,
        ),
    )
    item_totals = (
        select(
            InventoryStockMovement.item_id.label("item_id"),
            func.sum(_signed).label("total_stock"),
        )
        .where(InventoryStockMovement.school_id == school_id)
        .group_by(InventoryStockMovement.item_id)
        .subquery()
    )
    low_stock_items = await _scalar(
        session,
        select(func.count())
        .select_from(InventoryItem)
        .outerjoin(item_totals, item_totals.c.item_id == InventoryItem.id)
        .where(
            InventoryItem.school_id == school_id,
            InventoryItem.deleted_at.is_(None),
            InventoryItem.status != EntityStatus.ARCHIVED.value,
            func.coalesce(item_totals.c.total_stock, 0) < InventoryItem.minimum_stock,
        ),
    )
    assets_total = await _scalar(
        session,
        select(func.count()).select_from(Asset).where(
            Asset.school_id == school_id,
            Asset.deleted_at.is_(None),
            Asset.archived_at.is_(None),
        ),
    )
    asset_rows = (
        await session.execute(
            select(Asset.status, func.count())
            .where(
                Asset.school_id == school_id,
                Asset.deleted_at.is_(None),
                Asset.archived_at.is_(None),
            )
            .group_by(Asset.status)
        )
    ).all()
    assets_by_status = {status: int(count) for status, count in asset_rows}

    hostels_total = await _scalar(
        session,
        select(func.count()).select_from(Hostel).where(
            Hostel.school_id == school_id,
            Hostel.deleted_at.is_(None),
            Hostel.status != EntityStatus.ARCHIVED.value,
        ),
    )
    rooms_total = await _scalar(
        session,
        select(func.count()).select_from(HostelRoom).where(
            HostelRoom.school_id == school_id,
            HostelRoom.deleted_at.is_(None),
            HostelRoom.status != EntityStatus.ARCHIVED.value,
        ),
    )
    beds_total = await _scalar(
        session,
        select(func.count()).select_from(HostelBed).where(
            HostelBed.school_id == school_id,
            HostelBed.deleted_at.is_(None),
            HostelBed.archived_at.is_(None),
            HostelBed.status == BedStatus.ACTIVE.value,
        ),
    )
    active_allocations = await _scalar(
        session,
        select(func.count()).select_from(HostelAllocation).where(
            HostelAllocation.school_id == school_id,
            HostelAllocation.status == AllocationStatus.ACTIVE.value,
        ),
    )

    return SchoolOperationsSummary(
        school_id=school_id,
        transport=TransportSummary(
            routes_total=routes_total,
            routes_active=routes_active,
            stops_total=stops_total,
            vehicles_total=vehicles_total,
            vehicles_active=vehicles_active,
            active_route_assignments=active_route_assignments,
            active_student_assignments=active_student_assignments,
        ),
        library=LibrarySummary(
            books_total=books_total,
            copies_total=copies_total,
            copies_available=copies_available,
            active_loans=active_loans,
            overdue_loans=overdue_loans,
            pending_reservations=pending_reservations,
        ),
        inventory=InventorySummary(
            items_total=items_total,
            locations_total=locations_total,
            low_stock_items=low_stock_items,
            assets_total=assets_total,
            assets_by_status=assets_by_status,
        ),
        hostel=HostelSummary(
            hostels_total=hostels_total,
            rooms_total=rooms_total,
            beds_total=beds_total,
            occupied_beds=active_allocations,
            active_allocations=active_allocations,
        ),
    )


@router.get("/schools/{school_id}/summary", response_model=SchoolOperationsSummary)
async def school_operations_summary(
    school_id: str,
    ctx: RequestContext = Depends(require(P_PLATFORM_OPERATIONS_READ)),
    session: SessionDep = None,
) -> SchoolOperationsSummary:
    if not ctx.is_platform_admin or ctx.school_id != school_id:
        raise NotFoundError("The school was not found.", code="SCHOOL_NOT_FOUND")
    return await _school_summary(session, school_id)


@router.get("/overview", response_model=SchoolOperationsSummary)
async def operations_overview(
    ctx: RequestContext = Depends(require(P_PLATFORM_OPERATIONS_READ)),
    session: SessionDep = None,
) -> SchoolOperationsSummary:
    """Aggregate summary for the school explicitly selected via X-School-ID."""
    if not ctx.is_platform_admin or ctx.school_id is None:
        raise NotFoundError("The school was not found.", code="SCHOOL_NOT_FOUND")
    return await _school_summary(session, ctx.school_id)
