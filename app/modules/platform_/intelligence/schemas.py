"""Platform intelligence oversight DTOs — aggregate only, no school PII."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel


class PlatformIntelligenceOverview(BaseModel):
    generated_at: datetime
    outbox: dict[str, int]
    background_jobs: dict[str, int]
    reporting: dict[str, int]
    automation: dict[str, int]
    ai: dict[str, Any]
    configuration: dict[str, Any]
