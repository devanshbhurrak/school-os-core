"""Notification channel providers — in-app + queued external delivery.

The outbox dispatcher fans a domain event out to every registered channel:

* `InAppChannel` writes a deduplicated `notifications` row directly.
* `EmailChannel` / `SmsChannel` enqueue `notification_deliveries` rows only.
  They never call an external provider inside the dispatcher transaction; the
  delivery worker performs provider calls outside the transaction with retries,
  bounded backoff and attempt history.

A channel send must be idempotent: the dispatcher retries failed events, so
deduplication uses stable event keys and unique constraints.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.types import gen_ulid
from app.modules.notifications.models import Notification, NotificationDelivery
from app.modules.notifications.repository import is_channel_enabled

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class ChannelMessage:
    """A single deliverable unit, fanned out to one user."""

    user_id: str
    organization_id: str
    school_id: str | None
    type: str  # NotificationType value: ANNOUNCEMENT | ATTENDANCE | ENROLLMENT | SYSTEM
    title: str
    body: str | None = None
    entity_type: str | None = None
    entity_id: str | None = None
    # Idempotency key: f"{event_name}:{event_id}:{user_id}". Providers reuse it.
    dedupe_key: str = ""


class ChannelProvider(Protocol):
    """Interface every channel (in-app, email, SMS) implements."""

    name: str

    async def send(self, session: AsyncSession, message: ChannelMessage) -> None:
        """Deliver one message. Must be safe to call twice (idempotent)."""
        ...


class InAppChannel:
    """Persist a notification row (portal bell + list page)."""

    name = "inapp"

    async def send(self, session: AsyncSession, message: ChannelMessage) -> None:
        enabled = await is_channel_enabled(
            session,
            user_id=message.user_id,
            org_id=message.organization_id,
            notification_type=message.type,
            channel="INAPP",
        )
        if not enabled:
            return

        # Legacy entity dedupe: one notification per (user, type, entity).
        conditions = [
            Notification.user_id == message.user_id,
            Notification.organization_id == message.organization_id,
            Notification.type == message.type,
        ]
        for column, value in (
            (Notification.related_entity_type, message.entity_type),
            (Notification.related_entity_id, message.entity_id),
        ):
            conditions.append(column.is_(None) if value is None else column == value)
        existing = await session.scalar(select(Notification.id).where(*conditions))
        if existing is not None:
            return

        values = {
            "id": gen_ulid(),
            "user_id": message.user_id,
            "organization_id": message.organization_id,
            "school_id": message.school_id,
            "type": message.type,
            "title": message.title,
            "body": message.body,
            "related_entity_type": message.entity_type,
            "related_entity_id": message.entity_id,
            "dedupe_key": message.dedupe_key or None,
            "is_read": False,
        }
        stmt = pg_insert(Notification).values(**values)
        if message.dedupe_key:
            stmt = stmt.on_conflict_do_nothing(index_elements=["dedupe_key"])
        await session.execute(stmt)


class DeliveryChannel:
    """Queue an external delivery row; never performs network I/O."""

    def __init__(self, channel: str, name: str, *, configured: bool) -> None:
        self.channel = channel
        self.name = name
        self._configured = configured

    def is_configured(self) -> bool:
        return self._configured

    async def send(self, session: AsyncSession, message: ChannelMessage) -> None:
        settings = get_settings()
        configured = (
            settings.email_provider_configured
            if self.channel == "EMAIL"
            else settings.sms_provider_configured
        )
        if not configured:
            return
        enabled = await is_channel_enabled(
            session,
            user_id=message.user_id,
            org_id=message.organization_id,
            notification_type=message.type,
            channel=self.channel,
        )
        if not enabled:
            return

        key_base = message.dedupe_key or (
            f"{message.type}:{message.entity_type}:{message.entity_id}:{message.user_id}"
        )
        idempotency_key = f"{key_base}:{self.channel}"[:200]
        existing = await session.scalar(
            select(NotificationDelivery.id).where(
                NotificationDelivery.idempotency_key == idempotency_key
            )
        )
        if existing is not None:
            return
        stmt = (
            pg_insert(NotificationDelivery)
            .values(
                id=gen_ulid(),
                user_id=message.user_id,
                organization_id=message.organization_id,
                school_id=message.school_id,
                channel=self.channel,
                notification_type=message.type,
                title=message.title,
                body=message.body,
                related_entity_type=message.entity_type,
                related_entity_id=message.entity_id,
                idempotency_key=idempotency_key,
                status="PENDING",
                attempts=0,
                max_attempts=settings.delivery_max_attempts,
                next_attempt_at=datetime.now(UTC),
            )
            .on_conflict_do_nothing(index_elements=["idempotency_key"])
        )
        await session.execute(stmt)


class EmailChannelStub(DeliveryChannel):
    """Backward-compatible alias: queues email deliveries (no network I/O)."""

    def __init__(self) -> None:
        settings = get_settings()
        super().__init__("EMAIL", "email", configured=settings.email_provider_configured)


class WhatsAppChannelStub:
    """Phase-4 hook: logs instead of sending. Replace with Meta Cloud API."""

    name = "whatsapp"

    async def send(self, session: AsyncSession, message: ChannelMessage) -> None:
        logger.info(
            "whatsapp_stub_send",
            extra={"user_id": message.user_id, "title": message.title},
        )


@dataclass
class ChannelRegistry:
    """Ordered set of channels; every message fans out to all enabled ones."""

    _channels: dict[str, ChannelProvider] = field(default_factory=dict)

    def register(self, provider: ChannelProvider) -> None:
        self._channels[provider.name] = provider

    def unregister(self, name: str) -> None:
        self._channels.pop(name, None)

    @property
    def channels(self) -> list[ChannelProvider]:
        return list(self._channels.values())

    async def broadcast(self, session: AsyncSession, message: ChannelMessage) -> None:
        for provider in self.channels:
            await provider.send(session, message)


# Default registry: in-app + queued external deliveries. External channels only
# enqueue rows when their provider is configured.
default_registry = ChannelRegistry()
default_registry.register(InAppChannel())
default_registry.register(DeliveryChannel(
    "EMAIL", "email", configured=get_settings().email_provider_configured
))
default_registry.register(DeliveryChannel(
    "SMS", "sms", configured=get_settings().sms_provider_configured
))


def register_channel(provider: ChannelProvider) -> None:
    """Phase-4 entry point: `register_channel(provider)`."""
    default_registry.register(provider)
