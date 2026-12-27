"""Aggregated platform operations summary schemas (no individual records)."""
from __future__ import annotations

from pydantic import BaseModel


class TransportSummary(BaseModel):
    routes_total: int
    routes_active: int
    stops_total: int
    vehicles_total: int
    vehicles_active: int
    active_route_assignments: int
    active_student_assignments: int


class LibrarySummary(BaseModel):
    books_total: int
    copies_total: int
    copies_available: int
    active_loans: int
    overdue_loans: int
    pending_reservations: int


class InventorySummary(BaseModel):
    items_total: int
    locations_total: int
    low_stock_items: int
    assets_total: int
    assets_by_status: dict[str, int]


class HostelSummary(BaseModel):
    hostels_total: int
    rooms_total: int
    beds_total: int
    occupied_beds: int
    active_allocations: int


class SchoolOperationsSummary(BaseModel):
    school_id: str
    transport: TransportSummary
    library: LibrarySummary
    inventory: InventorySummary
    hostel: HostelSummary
