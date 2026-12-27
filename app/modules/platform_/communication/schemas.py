"""Platform communication oversight schemas (read-only, no message content)."""
from __future__ import annotations

from pydantic import BaseModel


class ProviderStatus(BaseModel):
    email_configured: bool
    sms_configured: bool


class OutboxHealth(BaseModel):
    pending: int
    processing: int
    sent: int
    failed: int
    dead_lettered: int


class DeliveryHealth(BaseModel):
    pending: int
    processing: int
    sent: int
    retrying: int
    failed: int
    skipped: int
    dead_lettered: int
    by_channel: dict[str, dict[str, int]]


class CommunicationOverview(BaseModel):
    providers: ProviderStatus
    outbox: OutboxHealth
    deliveries: DeliveryHealth
    notifications_total: int


class SchoolCommunicationSummary(BaseModel):
    school_id: str
    announcements_by_status: dict[str, int]
    recipients_snapshotted: int
    notifications_total: int
    deliveries_by_status: dict[str, int]
