"""Notification ORM models — in-app notifications, preferences and delivery."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import PKMixin, TimestampMixin
from app.db.types import ULIDType, enum_check
from app.modules.notifications.enums import (
    DeliveryStatus,
    NotificationChannel,
    NotificationType,
)


class Notification(PKMixin, TimestampMixin, Base):
    """A notification delivered to a specific user."""

    __tablename__ = "notifications"

    user_id: Mapped[str] = mapped_column(ULIDType, nullable=False, index=True)
    school_id: Mapped[str | None] = mapped_column(ULIDType, nullable=True, index=True)
    organization_id: Mapped[str] = mapped_column(ULIDType, nullable=False)
    type: Mapped[str] = mapped_column(String(50), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    related_entity_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    related_entity_id: Mapped[str | None] = mapped_column(ULIDType, nullable=True)
    dedupe_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_notifications_user_unread", "user_id", "is_read", "created_at"),
        UniqueConstraint("dedupe_key", name="uq_notifications_dedupe_key"),
        enum_check("type", NotificationType, "ck_notifications_type"),
    )


class NotificationPreference(PKMixin, TimestampMixin, Base):
    """Per-user channel preference for one notification type in an organization.

    Defaults to enabled when no row exists. Users may opt out of a channel for a
    notification type; school policy enforcement can layer on top later.
    """

    __tablename__ = "notification_preferences"

    user_id: Mapped[str] = mapped_column(ULIDType, nullable=False, index=True)
    organization_id: Mapped[str] = mapped_column(ULIDType, nullable=False, index=True)
    school_id: Mapped[str | None] = mapped_column(ULIDType, nullable=True, index=True)
    notification_type: Mapped[str] = mapped_column(String(50), nullable=False)
    channel: Mapped[str] = mapped_column(
        String(20), nullable=False, default=NotificationChannel.INAPP.value,
        server_default=NotificationChannel.INAPP.value,
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))

    __table_args__ = (
        UniqueConstraint(
            "user_id", "organization_id", "school_id", "notification_type", "channel",
            name="uq_notification_preferences_scope",
            postgresql_nulls_not_distinct=True,
        ),
        enum_check("notification_type", NotificationType, "ck_notification_preferences_type"),
        enum_check("channel", NotificationChannel, "ck_notification_preferences_channel"),
    )


class NotificationDelivery(PKMixin, TimestampMixin, Base):
    """Queued outbound delivery for an external channel (email/SMS).

    Rows are written in the same transaction as the notification fan-out and
    delivered asynchronously by the delivery worker. External provider calls
    never happen inside a domain transaction.
    """

    __tablename__ = "notification_deliveries"

    user_id: Mapped[str] = mapped_column(ULIDType, nullable=False, index=True)
    organization_id: Mapped[str] = mapped_column(ULIDType, nullable=False, index=True)
    school_id: Mapped[str | None] = mapped_column(ULIDType, nullable=True, index=True)
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    notification_type: Mapped[str] = mapped_column(String(50), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    related_entity_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    related_entity_id: Mapped[str | None] = mapped_column(ULIDType, nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=DeliveryStatus.PENDING.value,
        server_default=DeliveryStatus.PENDING.value,
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="5")
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_notification_deliveries_idempotency_key"),
        Index(
            "ix_notification_deliveries_due",
            "next_attempt_at",
            postgresql_where=text("status IN ('PENDING', 'RETRYING', 'FAILED')"),
        ),
        Index(
            "ix_notification_deliveries_lock",
            "locked_at",
            postgresql_where=text("status = 'PROCESSING'"),
        ),
        enum_check("channel", NotificationChannel, "ck_notification_deliveries_channel"),
        enum_check("notification_type", NotificationType, "ck_notification_deliveries_type"),
        enum_check("status", DeliveryStatus, "ck_notification_deliveries_status"),
    )


class NotificationDeliveryAttempt(PKMixin, TimestampMixin, Base):
    """Append-only attempt history for a delivery."""

    __tablename__ = "notification_delivery_attempts"

    delivery_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("notification_deliveries.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    organization_id: Mapped[str] = mapped_column(ULIDType, nullable=False, index=True)
    school_id: Mapped[str | None] = mapped_column(ULIDType, nullable=True, index=True)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    provider_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    provider_message_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
