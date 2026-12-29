"""Intelligence / analytics permission codes."""
from __future__ import annotations

from app.core.permissions import Action, registry

P_DASHBOARD_READ = registry.register(
    "intelligence", "dashboard", Action.READ, "View school operational analytics"
)
P_REPORT_READ = registry.register(
    "intelligence", "report", Action.READ, "Run a school intelligence report"
)
P_REPORT_EXPORT = registry.register(
    "intelligence", "report", Action.EXPORT, "Export a school intelligence report"
)
P_INSIGHT_LIST = registry.register(
    "intelligence", "insight", Action.LIST, "View deterministic school insights"
)
