"""Automation permission codes.

Automation permissions are not granted to teachers, staff, parents or students
by default. They are explicit tenant grants.
"""
from __future__ import annotations

from app.core.permissions import Action, registry

P_AUTOMATION_LIST = registry.register(
    "automation", "automation", Action.LIST, "List school automations"
)
P_AUTOMATION_READ = registry.register(
    "automation", "automation", Action.READ, "View a school automation"
)
P_AUTOMATION_CREATE = registry.register(
    "automation", "automation", Action.CREATE, "Create a school automation"
)
P_AUTOMATION_UPDATE = registry.register(
    "automation", "automation", Action.UPDATE, "Update a school automation"
)
P_AUTOMATION_ACTIVATE = registry.register(
    "automation", "automation", "activate", "Enable or reactivate a school automation"
)
P_AUTOMATION_PAUSE = registry.register(
    "automation", "automation", "pause", "Pause an active school automation"
)
P_AUTOMATION_ARCHIVE = registry.register(
    "automation", "automation", Action.ARCHIVE, "Archive a school automation"
)
P_AUTOMATION_RUN_LIST = registry.register(
    "automation", "automation_run", Action.LIST, "View automation execution history"
)
