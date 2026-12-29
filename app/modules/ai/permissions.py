"""AI permission codes.

These permissions are not granted to teachers, staff, parents or students by
default. Tenant roles must be granted them explicitly.
"""
from __future__ import annotations

from app.core.permissions import registry

P_AI_ASSISTANT_QUERY = registry.register(
    "ai", "assistant", "query", "Ask the restricted reporting assistant"
)
P_AI_SUMMARY_CREATE = registry.register(
    "ai", "summary", "create", "Generate an assisted summary of an authorized report"
)
