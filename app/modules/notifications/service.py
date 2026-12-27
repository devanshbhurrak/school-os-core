"""Notification business logic."""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext
from app.core.errors import InvalidRequestError, NotFoundError
from app.core.pagination import CursorPage
from app.modules.notifications import repository
from app.modules.notifications.enums import NotificationChannel, NotificationType
from app.modules.notifications.models import Notification
from app.modules.notifications.schemas import (
    NotificationListParams,
    NotificationPreferenceRead,
    NotificationPreferencesResponse,
    NotificationPreferencesUpdate,
    UnreadCountResponse,
)
from app.modules.platform_.audit.service import audit


async def list_notifications(
    session: AsyncSession, ctx: RequestContext, params: NotificationListParams
) -> CursorPage[Notification]:
    return await repository.list_for_user(session, ctx.user_id, ctx.organization_id, params)


async def mark_read(
    session: AsyncSession, ctx: RequestContext, notification_id: str
) -> Notification:
    notif = await repository.mark_read(session, notification_id, ctx.user_id)
    if notif is None:
        raise NotFoundError("The notification was not found.", code="NOTIFICATION_NOT_FOUND")
    return notif


async def mark_all_read(session: AsyncSession, ctx: RequestContext) -> int:
    return await repository.mark_all_read(session, ctx.user_id, ctx.organization_id)


async def get_unread_count(session: AsyncSession, ctx: RequestContext) -> UnreadCountResponse:
    count = await repository.count_unread(session, ctx.user_id, ctx.organization_id)
    return UnreadCountResponse(count=count)


def _default_enabled(channel: NotificationChannel) -> bool:
    return channel == NotificationChannel.INAPP


async def get_preferences(
    session: AsyncSession, ctx: RequestContext
) -> NotificationPreferencesResponse:
    rows = await repository.list_preferences(session, ctx.user_id, ctx.organization_id)
    stored = {(r.notification_type, r.channel): r.enabled for r in rows}
    prefs: list[NotificationPreferenceRead] = []
    for ntype in NotificationType:
        for channel in NotificationChannel:
            enabled = stored.get(
                (ntype.value, channel.value), _default_enabled(channel)
            )
            prefs.append(NotificationPreferenceRead(
                notification_type=ntype, channel=channel, enabled=enabled
            ))
    return NotificationPreferencesResponse(preferences=prefs)


async def update_preferences(
    session: AsyncSession,
    ctx: RequestContext,
    data: NotificationPreferencesUpdate,
) -> NotificationPreferencesResponse:
    if ctx.organization_id is None:
        raise InvalidRequestError("No organization context is set for this request.")
    for item in data.preferences:
        await repository.upsert_preference(
            session,
            user_id=ctx.user_id,
            org_id=ctx.organization_id,
            notification_type=item.notification_type.value,
            channel=item.channel.value,
            enabled=item.enabled,
        )
    await audit(
        session,
        ctx,
        action="NOTIFICATION_PREFERENCES_UPDATED",
        entity_type="notification_preference",
        entity_id=None,
        summary=f"Updated {len(data.preferences)} notification preference(s)",
        after={
            "count": len(data.preferences),
            "items": [
                {
                    "type": p.notification_type.value,
                    "channel": p.channel.value,
                    "enabled": p.enabled,
                }
                for p in data.preferences
            ],
        },
    )
    return await get_preferences(session, ctx)


async def create_notification(
    session: AsyncSession,
    *,
    user_id: str,
    org_id: str,
    school_id: str | None = None,
    type: str,
    title: str,
    body: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    dedupe_key: str | None = None,
) -> Notification:
    instance = Notification(
        user_id=user_id,
        organization_id=org_id,
        school_id=school_id,
        type=type,
        title=title,
        body=body,
        related_entity_type=entity_type,
        related_entity_id=entity_id,
        dedupe_key=dedupe_key,
    )
    session.add(instance)
    await session.flush()
    return instance
