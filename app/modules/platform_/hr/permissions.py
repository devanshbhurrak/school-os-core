"""Platform HR oversight permissions (read-only, platform-only)."""
from __future__ import annotations

from app.core.permissions import Action, registry

P_PLATFORM_HR_READ = registry.register(
    "platform",
    "hr",
    Action.READ,
    "View aggregated HR operational summaries (read-only, no personal data)",
    platform_only=True,
)
