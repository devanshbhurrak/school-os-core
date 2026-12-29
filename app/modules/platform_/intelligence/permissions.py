"""Platform intelligence oversight permission (platform only)."""
from __future__ import annotations

from app.core.permissions import registry

P_PLATFORM_INTELLIGENCE_READ = registry.register(
    "platform",
    "intelligence",
    "read",
    "View aggregated platform intelligence, AI and automation health",
    platform_only=True,
)
