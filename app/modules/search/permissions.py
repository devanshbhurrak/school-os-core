"""Global search permission code."""
from __future__ import annotations

from app.core.permissions import Action, registry

P_SEARCH_GLOBAL_READ = registry.register(
    "search", "global", Action.READ, "Search people within the caller's data scope"
)
