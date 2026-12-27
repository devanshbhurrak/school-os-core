"""Platform operations oversight permissions (read-only, platform-only)."""
from __future__ import annotations

from app.core.permissions import Action, registry

P_PLATFORM_OPERATIONS_READ = registry.register(
    "platform",
    "operations",
    Action.READ,
    "View aggregated school operations summaries (read-only, no personal data)",
    platform_only=True,
)
