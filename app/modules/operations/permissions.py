"""School Operations permission codes.

Permissions are domain-specific so administrators can grant transport,
library, inventory or hostel duties independently. They are not granted to
teachers/staff/parents by default.
"""
from __future__ import annotations

from app.core.permissions import Action, registry


def _tenant(resource: str, action: str, label: str) -> str:
    return registry.register("operations", resource, action, label)


# --- Transport --------------------------------------------------------------
P_ROUTE_LIST = _tenant("transport_route", Action.LIST, "List transport routes")
P_ROUTE_READ = _tenant("transport_route", Action.READ, "View a transport route")
P_ROUTE_CREATE = _tenant("transport_route", Action.CREATE, "Create a transport route")
P_ROUTE_UPDATE = _tenant("transport_route", Action.UPDATE, "Update a transport route")
P_ROUTE_ARCHIVE = _tenant("transport_route", Action.ARCHIVE, "Archive a transport route")

P_STOP_LIST = _tenant("transport_stop", Action.LIST, "List route stops")
P_STOP_READ = _tenant("transport_stop", Action.READ, "View a route stop")
P_STOP_CREATE = _tenant("transport_stop", Action.CREATE, "Create a route stop")
P_STOP_UPDATE = _tenant("transport_stop", Action.UPDATE, "Update a route stop")
P_STOP_ARCHIVE = _tenant("transport_stop", Action.ARCHIVE, "Archive a route stop")

P_VEHICLE_LIST = _tenant("transport_vehicle", Action.LIST, "List vehicles")
P_VEHICLE_READ = _tenant("transport_vehicle", Action.READ, "View a vehicle")
P_VEHICLE_CREATE = _tenant("transport_vehicle", Action.CREATE, "Create a vehicle")
P_VEHICLE_UPDATE = _tenant("transport_vehicle", Action.UPDATE, "Update a vehicle")
P_VEHICLE_ARCHIVE = _tenant("transport_vehicle", Action.ARCHIVE, "Archive a vehicle")

P_ROUTE_ASSIGNMENT_LIST = _tenant(
    "transport_route_assignment", Action.LIST, "List route vehicle assignments"
)
P_ROUTE_ASSIGNMENT_READ = _tenant(
    "transport_route_assignment", Action.READ, "View a route vehicle assignment"
)
P_ROUTE_ASSIGNMENT_CREATE = _tenant(
    "transport_route_assignment", Action.CREATE, "Assign a vehicle and staff to a route"
)
P_ROUTE_ASSIGNMENT_UPDATE = _tenant(
    "transport_route_assignment", Action.UPDATE, "Update or end a route assignment"
)

P_STUDENT_ASSIGNMENT_LIST = _tenant(
    "transport_student_assignment", Action.LIST, "List student transport assignments"
)
P_STUDENT_ASSIGNMENT_READ = _tenant(
    "transport_student_assignment", Action.READ, "View a student transport assignment"
)
P_STUDENT_ASSIGNMENT_CREATE = _tenant(
    "transport_student_assignment", Action.CREATE, "Assign a student to transport"
)
P_STUDENT_ASSIGNMENT_UPDATE = _tenant(
    "transport_student_assignment", Action.UPDATE, "Change or end a student transport assignment"
)

# --- Library ----------------------------------------------------------------
P_BOOK_LIST = _tenant("library_book", Action.LIST, "List library catalogue")
P_BOOK_READ = _tenant("library_book", Action.READ, "View a library catalogue record")
P_BOOK_CREATE = _tenant("library_book", Action.CREATE, "Create a library catalogue record")
P_BOOK_UPDATE = _tenant("library_book", Action.UPDATE, "Update a library catalogue record")
P_BOOK_ARCHIVE = _tenant("library_book", Action.ARCHIVE, "Archive a library catalogue record")

P_COPY_LIST = _tenant("library_copy", Action.LIST, "List library copies")
P_COPY_READ = _tenant("library_copy", Action.READ, "View a library copy")
P_COPY_CREATE = _tenant("library_copy", Action.CREATE, "Add a library copy")
P_COPY_UPDATE = _tenant("library_copy", Action.UPDATE, "Update a library copy status")

P_POLICY_LIST = _tenant("library_policy", Action.LIST, "List library lending policies")
P_POLICY_READ = _tenant("library_policy", Action.READ, "View a library lending policy")
P_POLICY_CREATE = _tenant("library_policy", Action.CREATE, "Create a library lending policy")
P_POLICY_UPDATE = _tenant("library_policy", Action.UPDATE, "Update or end a library policy")

P_LOAN_LIST = _tenant("library_loan", Action.LIST, "List book loans")
P_LOAN_READ = _tenant("library_loan", Action.READ, "View a book loan")
P_LOAN_CREATE = _tenant("library_loan", Action.CREATE, "Issue a library copy")
P_LOAN_RETURN = _tenant("library_loan", "return", "Record a library return")
P_LOAN_RENEW = _tenant("library_loan", "renew", "Renew a library loan")

P_RESERVATION_LIST = _tenant(
    "library_reservation", Action.LIST, "List library reservations"
)
P_RESERVATION_READ = _tenant(
    "library_reservation", Action.READ, "View a library reservation"
)
P_RESERVATION_CREATE = _tenant(
    "library_reservation", Action.CREATE, "Reserve a library book"
)
P_RESERVATION_CANCEL = _tenant(
    "library_reservation", "cancel", "Cancel a library reservation"
)

# --- Inventory and assets ---------------------------------------------------
P_INVENTORY_CATEGORY_LIST = _tenant(
    "inventory_category", Action.LIST, "List inventory categories"
)
P_INVENTORY_CATEGORY_READ = _tenant(
    "inventory_category", Action.READ, "View an inventory category"
)
P_INVENTORY_CATEGORY_CREATE = _tenant(
    "inventory_category", Action.CREATE, "Create an inventory category"
)
P_INVENTORY_CATEGORY_UPDATE = _tenant(
    "inventory_category", Action.UPDATE, "Update an inventory category"
)
P_INVENTORY_CATEGORY_ARCHIVE = _tenant(
    "inventory_category", Action.ARCHIVE, "Archive an inventory category"
)

P_INVENTORY_LOCATION_LIST = _tenant(
    "inventory_location", Action.LIST, "List stock locations"
)
P_INVENTORY_LOCATION_READ = _tenant(
    "inventory_location", Action.READ, "View a stock location"
)
P_INVENTORY_LOCATION_CREATE = _tenant(
    "inventory_location", Action.CREATE, "Create a stock location"
)
P_INVENTORY_LOCATION_UPDATE = _tenant(
    "inventory_location", Action.UPDATE, "Update a stock location"
)
P_INVENTORY_LOCATION_ARCHIVE = _tenant(
    "inventory_location", Action.ARCHIVE, "Archive a stock location"
)

P_INVENTORY_ITEM_LIST = _tenant("inventory_item", Action.LIST, "List inventory items")
P_INVENTORY_ITEM_READ = _tenant("inventory_item", Action.READ, "View an inventory item")
P_INVENTORY_ITEM_CREATE = _tenant(
    "inventory_item", Action.CREATE, "Create an inventory item"
)
P_INVENTORY_ITEM_UPDATE = _tenant(
    "inventory_item", Action.UPDATE, "Update an inventory item"
)
P_INVENTORY_ITEM_ARCHIVE = _tenant(
    "inventory_item", Action.ARCHIVE, "Archive an inventory item"
)

P_STOCK_MOVEMENT_LIST = _tenant(
    "inventory_stock_movement", Action.LIST, "List stock movements and balances"
)
P_STOCK_MOVEMENT_READ = _tenant(
    "inventory_stock_movement", Action.READ, "View a stock movement"
)
P_STOCK_MOVEMENT_CREATE = _tenant(
    "inventory_stock_movement", Action.CREATE, "Record a stock movement"
)

P_ASSET_LIST = _tenant("inventory_asset", Action.LIST, "List assets")
P_ASSET_READ = _tenant("inventory_asset", Action.READ, "View an asset")
P_ASSET_CREATE = _tenant("inventory_asset", Action.CREATE, "Create an asset")
P_ASSET_UPDATE = _tenant("inventory_asset", Action.UPDATE, "Update an asset")
P_ASSET_ARCHIVE = _tenant("inventory_asset", Action.ARCHIVE, "Archive an asset")

P_ASSET_ASSIGNMENT_LIST = _tenant(
    "inventory_asset_assignment", Action.LIST, "List asset assignments"
)
P_ASSET_ASSIGNMENT_READ = _tenant(
    "inventory_asset_assignment", Action.READ, "View an asset assignment"
)
P_ASSET_ASSIGNMENT_CREATE = _tenant(
    "inventory_asset_assignment", Action.CREATE, "Assign an asset"
)
P_ASSET_ASSIGNMENT_END = _tenant(
    "inventory_asset_assignment", "end", "End an asset assignment"
)

P_ASSET_EVENT_LIST = _tenant(
    "inventory_asset_event", Action.LIST, "List asset history events"
)
P_ASSET_EVENT_READ = _tenant(
    "inventory_asset_event", Action.READ, "View an asset history event"
)
P_ASSET_EVENT_CREATE = _tenant(
    "inventory_asset_event", Action.CREATE, "Record an asset event"
)

# --- Hostel -----------------------------------------------------------------
P_HOSTEL_LIST = _tenant("hostel", Action.LIST, "List hostels")
P_HOSTEL_READ = _tenant("hostel", Action.READ, "View a hostel")
P_HOSTEL_CREATE = _tenant("hostel", Action.CREATE, "Create a hostel")
P_HOSTEL_UPDATE = _tenant("hostel", Action.UPDATE, "Update a hostel")
P_HOSTEL_ARCHIVE = _tenant("hostel", Action.ARCHIVE, "Archive a hostel")

P_HOSTEL_ROOM_LIST = _tenant("hostel_room", Action.LIST, "List hostel rooms")
P_HOSTEL_ROOM_READ = _tenant("hostel_room", Action.READ, "View a hostel room")
P_HOSTEL_ROOM_CREATE = _tenant("hostel_room", Action.CREATE, "Create a hostel room")
P_HOSTEL_ROOM_UPDATE = _tenant("hostel_room", Action.UPDATE, "Update a hostel room")
P_HOSTEL_ROOM_ARCHIVE = _tenant("hostel_room", Action.ARCHIVE, "Archive a hostel room")

P_HOSTEL_BED_LIST = _tenant("hostel_bed", Action.LIST, "List hostel beds")
P_HOSTEL_BED_READ = _tenant("hostel_bed", Action.READ, "View a hostel bed")
P_HOSTEL_BED_CREATE = _tenant("hostel_bed", Action.CREATE, "Create a hostel bed")
P_HOSTEL_BED_UPDATE = _tenant("hostel_bed", Action.UPDATE, "Update a hostel bed")
P_HOSTEL_BED_ARCHIVE = _tenant("hostel_bed", Action.ARCHIVE, "Archive a hostel bed")

P_ALLOCATION_LIST = _tenant(
    "hostel_allocation", Action.LIST, "List hostel bed allocations"
)
P_ALLOCATION_READ = _tenant(
    "hostel_allocation", Action.READ, "View a hostel bed allocation"
)
P_ALLOCATION_CREATE = _tenant(
    "hostel_allocation", Action.CREATE, "Allocate a hostel bed"
)
P_ALLOCATION_TRANSFER = _tenant(
    "hostel_allocation", "transfer", "Transfer a student between hostel beds"
)
P_ALLOCATION_END = _tenant("hostel_allocation", "end", "End a hostel allocation")
