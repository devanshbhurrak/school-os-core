"""Platform communication oversight permissions (read-only, platform-only)."""
from __future__ import annotations

from app.core.permissions import Action, registry

P_PLATFORM_COMMUNICATION_READ = registry.register(
    "platform",
    "communication",
    Action.READ,
    "View communication configuration and delivery health (read-only)",
    platform_only=True,
)
