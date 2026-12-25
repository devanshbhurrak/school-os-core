"""Calendar permission codes."""
from __future__ import annotations

from app.core.permissions import Action, registry

P_CALENDAR_LIST = registry.register("calendar", "calendar", Action.LIST, "List school calendars")
P_CALENDAR_READ = registry.register("calendar", "calendar", Action.READ, "View a school calendar")
P_CALENDAR_CREATE = registry.register("calendar", "calendar", Action.CREATE, "Create a school calendar")
P_CALENDAR_UPDATE = registry.register("calendar", "calendar", Action.UPDATE, "Update a school calendar")
P_CALENDAR_ARCHIVE = registry.register("calendar", "calendar", Action.ARCHIVE, "Archive a school calendar")
P_CALENDAR_RETROACTIVE = registry.register(
    "calendar",
    "calendar",
    "retroactive",
    "Make retroactive calendar corrections (past dates) with a reason",
)

P_WORKING_DAY_READ = registry.register(
    "calendar", "working_day", Action.READ, "View the weekly working-day pattern"
)
P_WORKING_DAY_UPDATE = registry.register(
    "calendar", "working_day", Action.UPDATE, "Configure the weekly working-day pattern"
)

P_EXCEPTION_LIST = registry.register(
    "calendar", "exception", Action.LIST, "List calendar exceptions and holidays"
)
P_EXCEPTION_READ = registry.register(
    "calendar", "exception", Action.READ, "View a calendar exception"
)
P_EXCEPTION_CREATE = registry.register(
    "calendar", "exception", Action.CREATE, "Create holidays, special working days and half days"
)
P_EXCEPTION_UPDATE = registry.register(
    "calendar", "exception", Action.UPDATE, "Update calendar exceptions"
)
P_EXCEPTION_DELETE = registry.register(
    "calendar", "exception", Action.DELETE, "Delete calendar exceptions"
)
P_EXCEPTION_BULK = registry.register(
    "calendar",
    "exception",
    "bulk_create",
    "Bulk-configure holidays and calendar exceptions",
)

P_EVENT_LIST = registry.register("calendar", "event", Action.LIST, "List school events")
P_EVENT_READ = registry.register("calendar", "event", Action.READ, "View a school event")
P_EVENT_CREATE = registry.register("calendar", "event", Action.CREATE, "Create school events")
P_EVENT_UPDATE = registry.register("calendar", "event", Action.UPDATE, "Update school events")
P_EVENT_DELETE = registry.register("calendar", "event", Action.DELETE, "Delete school events")
