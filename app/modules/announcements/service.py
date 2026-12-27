"""Announcement business logic."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext
from app.core.errors import InvalidRequestError, NotFoundError, StaleResourceError
from app.modules.announcements import repository
from app.modules.announcements.audience import (
    can_view_announcement,
    preview_audience,
    snapshot_recipients,
    validate_targets,
)
from app.modules.announcements.enums import (
    AnnouncementPublishMode,
    AnnouncementStatus,
)
from app.modules.announcements.models import Announcement
from app.modules.announcements.schemas import (
    AnnouncementCreate,
    AnnouncementPublish,
    AnnouncementUpdate,
)
from app.modules.platform_.audit.service import audit, snapshot
from app.modules.platform_.outbox.service import publish as publish_event

_SNAPSHOT_FIELDS = [
    "title", "priority", "publish_mode", "status",
    "published_at", "scheduled_at", "expires_at",
]


def _snap(a: Announcement) -> dict:
    data = snapshot(a, _SNAPSHOT_FIELDS)
    for key, value in list(data.items()):
        if isinstance(value, datetime):
            data[key] = value.isoformat()
    targets = a.__dict__.get("targets")
    if targets is not None:
        data["target_count"] = len(targets)
    return data


def _ensure_aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _worker_context(envelope: dict[str, Any], announcement: Announcement) -> RequestContext:
    raw_actor = envelope.get("actor_user_id")
    return RequestContext(
        user_id=str(raw_actor) if raw_actor else "",
        person_id=None,
        email=None,
        organization_id=announcement.organization_id,
        school_id=announcement.school_id,
        accessible_school_ids=frozenset({announcement.school_id}),
        permissions=frozenset(),
        request_id=str(envelope.get("request_id") or ""),
    )


async def _get_announcement_by_id(session: AsyncSession, announcement_id: str) -> Announcement | None:
    from sqlalchemy import select

    stmt = (
        select(Announcement)
        .where(Announcement.id == announcement_id, Announcement.deleted_at.is_(None))
    )
    return (await session.scalars(stmt)).first()


async def get_owned(session: AsyncSession, ctx: RequestContext, announcement_id: str) -> Announcement:
    if ctx.school_id is None:
        raise NotFoundError("The announcement was not found.", code="ANNOUNCEMENT_NOT_FOUND")
    obj = await repository.get_by_id(session, ctx.school_id, announcement_id)
    if obj is None:
        raise NotFoundError("The announcement was not found.", code="ANNOUNCEMENT_NOT_FOUND")
    return obj


async def get_visible(
    session: AsyncSession, ctx: RequestContext, announcement_id: str
) -> Announcement:
    obj = await get_owned(session, ctx, announcement_id)
    if not await can_view_announcement(session, ctx, obj):
        raise NotFoundError("The announcement was not found.", code="ANNOUNCEMENT_NOT_FOUND")
    return obj


async def create(session: AsyncSession, ctx: RequestContext, data: AnnouncementCreate) -> Announcement:
    if ctx.school_id is None or ctx.organization_id is None:
        raise InvalidRequestError("No school context is set for this request.")

    now = datetime.now(UTC)
    schedule_time = data.scheduled_at or data.published_at
    if schedule_time is not None:
        schedule_time = _ensure_aware(schedule_time)
    if data.expires_at is not None:
        data.expires_at = _ensure_aware(data.expires_at)
        if data.expires_at <= now:
            raise InvalidRequestError(
                "The expiry time must be in the future.",
                code="ANNOUNCEMENT_INVALID_EXPIRY",
            )

    status = AnnouncementStatus.DRAFT
    scheduled_at: datetime | None = None
    publish_mode = data.publish_mode
    if data.publish_mode == AnnouncementPublishMode.SCHEDULED and schedule_time is not None:
        if schedule_time <= now:
            raise InvalidRequestError(
                "Scheduled publication time must be in the future.",
                code="ANNOUNCEMENT_INVALID_SCHEDULE",
            )
        if data.expires_at is not None and data.expires_at <= schedule_time:
            raise InvalidRequestError(
                "Expiry must be after the scheduled publication time.",
                code="ANNOUNCEMENT_INVALID_EXPIRY",
            )
        status = AnnouncementStatus.SCHEDULED
        scheduled_at = schedule_time

    targets = await validate_targets(
        session,
        school_id=ctx.school_id,
        organization_id=ctx.organization_id,
        targets=data.targets,
    )

    instance = Announcement(
        school_id=ctx.school_id,
        organization_id=ctx.organization_id,
        created_by_id=ctx.user_id,
        title=data.title,
        body=data.body,
        priority=data.priority,
        publish_mode=publish_mode,
        expires_at=data.expires_at,
        status=status,
        scheduled_at=scheduled_at,
    )
    session.add(instance)
    await session.flush()

    await repository.replace_targets(
        session, instance.id, ctx.school_id, ctx.organization_id, targets
    )

    if status == AnnouncementStatus.SCHEDULED and scheduled_at is not None:
        await _enqueue_schedule_event(session, ctx, instance, scheduled_at)
        await audit(
            session, ctx,
            action="ANNOUNCEMENT_SCHEDULED",
            entity_type="announcement",
            entity_id=instance.id,
            summary=f"Announcement {instance.title!r} scheduled",
            after=_snap(instance),
        )
    else:
        await audit(
            session, ctx,
            action="ANNOUNCEMENT_CREATED",
            entity_type="announcement",
            entity_id=instance.id,
            summary=f"Announcement {instance.title!r} created",
            after=_snap(instance),
        )
    return instance


async def update(
    session: AsyncSession,
    ctx: RequestContext,
    announcement: Announcement,
    data: AnnouncementUpdate,
) -> Announcement:
    if announcement.version != data.version:
        raise StaleResourceError()
    if announcement.status not in (
        AnnouncementStatus.DRAFT.value,
        AnnouncementStatus.SCHEDULED.value,
    ):
        raise InvalidRequestError(
            "Only draft or scheduled announcements can be edited.",
            code="ANNOUNCEMENT_NOT_EDITABLE",
        )

    if data.targets is not None:
        validated = await validate_targets(
            session,
            school_id=announcement.school_id,
            organization_id=announcement.organization_id,
            targets=data.targets,
        )
    else:
        validated = None

    before = _snap(announcement)
    payload = data.model_dump(exclude={"version", "targets"}, exclude_none=True)
    if "publish_mode" in payload:
        new_mode = payload["publish_mode"]
        if new_mode == AnnouncementPublishMode.SCHEDULED and announcement.status == AnnouncementStatus.DRAFT.value:
            raise InvalidRequestError(
                "Use the schedule operation to schedule an announcement.",
                code="ANNOUNCEMENT_INVALID_SCHEDULE",
            )
        if new_mode == AnnouncementPublishMode.IMMEDIATE and announcement.status == AnnouncementStatus.SCHEDULED.value:
            announcement.status = AnnouncementStatus.DRAFT.value
            announcement.scheduled_at = None
        payload["publish_mode"] = new_mode.value if hasattr(new_mode, "value") else new_mode
    if "priority" in payload and hasattr(payload["priority"], "value"):
        payload["priority"] = payload["priority"].value
    if "expires_at" in payload:
        payload["expires_at"] = _ensure_aware(payload["expires_at"])
        if payload["expires_at"] <= datetime.now(UTC):
            raise InvalidRequestError(
                "The expiry time must be in the future.",
                code="ANNOUNCEMENT_INVALID_EXPIRY",
            )

    for field, value in payload.items():
        setattr(announcement, field, value)
    # Allow explicitly clearing expiry.
    if "expires_at" in data.model_fields_set and data.expires_at is None:
        announcement.expires_at = None
    announcement.updated_by_id = ctx.user_id
    await session.flush()

    if validated is not None:
        await repository.replace_targets(
            session, announcement.id, announcement.school_id,
            announcement.organization_id, validated,
        )

    await audit(
        session, ctx,
        action="ANNOUNCEMENT_UPDATED",
        entity_type="announcement",
        entity_id=announcement.id,
        summary=f"Announcement {announcement.title!r} updated",
        before=before,
        after=_snap(announcement),
    )
    return announcement


async def _enqueue_schedule_event(
    session: AsyncSession,
    ctx: RequestContext,
    announcement: Announcement,
    scheduled_at: datetime,
) -> None:
    payload = {
        "announcement_id": announcement.id,
        "scheduled_at": scheduled_at.isoformat(),
    }
    await publish_event(
        session,
        "ANNOUNCEMENT_SCHEDULED",
        payload=payload,
        ctx=ctx,
        entity_type="announcement",
        entity_id=announcement.id,
        next_attempt_at=scheduled_at,
    )
    # Cancel any prior schedule event by marking older rows superseded: the
    # handler checks the stored scheduled_at, so stale events become no-ops.


async def schedule(
    session: AsyncSession,
    ctx: RequestContext,
    announcement: Announcement,
    scheduled_at: datetime,
    version: int,
) -> Announcement:
    if announcement.version != version:
        raise StaleResourceError()
    if announcement.status not in (
        AnnouncementStatus.DRAFT.value,
        AnnouncementStatus.SCHEDULED.value,
    ):
        raise InvalidRequestError(
            "Only draft or scheduled announcements can be scheduled.",
            code="ANNOUNCEMENT_NOT_SCHEDULABLE",
        )
    scheduled_at = _ensure_aware(scheduled_at)
    now = datetime.now(UTC)
    if scheduled_at <= now:
        raise InvalidRequestError(
            "Scheduled publication time must be in the future.",
            code="ANNOUNCEMENT_INVALID_SCHEDULE",
        )
    if announcement.expires_at is not None and announcement.expires_at <= scheduled_at:
        raise InvalidRequestError(
            "Expiry must be after the scheduled publication time.",
            code="ANNOUNCEMENT_INVALID_EXPIRY",
        )

    before = _snap(announcement)
    announcement.status = AnnouncementStatus.SCHEDULED.value
    announcement.scheduled_at = scheduled_at
    announcement.publish_mode = AnnouncementPublishMode.SCHEDULED.value
    announcement.updated_by_id = ctx.user_id
    await session.flush()

    await _enqueue_schedule_event(session, ctx, announcement, scheduled_at)
    await audit(
        session, ctx,
        action="ANNOUNCEMENT_SCHEDULED",
        entity_type="announcement",
        entity_id=announcement.id,
        summary=f"Announcement {announcement.title!r} scheduled",
        before=before,
        after=_snap(announcement),
    )
    return announcement


async def _publish_now(
    session: AsyncSession,
    ctx: RequestContext,
    announcement: Announcement,
    *,
    before: dict | None = None,
) -> Announcement:
    if announcement.status == AnnouncementStatus.PUBLISHED.value:
        return announcement
    if announcement.status not in (
        AnnouncementStatus.DRAFT.value,
        AnnouncementStatus.SCHEDULED.value,
    ):
        raise InvalidRequestError(
            "Only draft or scheduled announcements can be published.",
            code="ANNOUNCEMENT_NOT_PUBLISHABLE",
        )

    before = before if before is not None else _snap(announcement)
    now = datetime.now(UTC)
    if announcement.expires_at is not None and announcement.expires_at <= now:
        raise InvalidRequestError(
            "The expiry time must be after the publication time.",
            code="ANNOUNCEMENT_INVALID_EXPIRY",
        )

    announcement.published_at = now
    announcement.scheduled_at = None
    announcement.status = AnnouncementStatus.PUBLISHED.value
    announcement.updated_by_id = ctx.user_id or announcement.updated_by_id
    await session.flush()

    target_rows = await repository.list_targets(session, announcement.id)
    targets = [
        {"target_type": t.target_type, "target_id": t.target_id} for t in target_rows
    ]
    await snapshot_recipients(
        session,
        announcement=announcement,
        targets=targets,
        as_of=now.date(),
    )

    await publish_event(
        session,
        "ANNOUNCEMENT_PUBLISHED",
        payload={
            "announcement_id": announcement.id,
            "title": announcement.title,
            "priority": announcement.priority,
            "targets": targets,
        },
        ctx=ctx,
        entity_type="announcement",
        entity_id=announcement.id,
    )
    if announcement.expires_at is not None:
        expires_at = _ensure_aware(announcement.expires_at)
        await publish_event(
            session,
            "ANNOUNCEMENT_EXPIRY",
            payload={
                "announcement_id": announcement.id,
                "expires_at": expires_at.isoformat(),
            },
            ctx=ctx,
            entity_type="announcement",
            entity_id=announcement.id,
            next_attempt_at=expires_at,
        )

    await audit(
        session, ctx,
        action="ANNOUNCEMENT_PUBLISHED",
        entity_type="announcement",
        entity_id=announcement.id,
        summary=f"Announcement {announcement.title!r} published",
        before=before,
        after=_snap(announcement),
    )
    return announcement


async def publish(
    session: AsyncSession,
    ctx: RequestContext,
    announcement: Announcement,
    data: AnnouncementPublish,
) -> Announcement:
    if announcement.version != data.version:
        raise StaleResourceError()
    if announcement.status not in (
        AnnouncementStatus.DRAFT.value,
        AnnouncementStatus.SCHEDULED.value,
    ):
        raise InvalidRequestError(
            "Only draft or scheduled announcements can be published.",
            code="ANNOUNCEMENT_NOT_PUBLISHABLE",
        )

    now = datetime.now(UTC)
    if data.published_at is not None:
        published_at = _ensure_aware(data.published_at)
        if published_at > now:
            return await schedule(session, ctx, announcement, published_at, data.version)

    return await _publish_now(session, ctx, announcement)


async def archive(
    session: AsyncSession,
    ctx: RequestContext,
    announcement: Announcement,
    version: int,
) -> Announcement:
    if announcement.status == AnnouncementStatus.ARCHIVED.value:
        raise InvalidRequestError("This announcement is already archived.", code="ALREADY_ARCHIVED")
    if announcement.version != version:
        raise StaleResourceError()

    before = _snap(announcement)
    announcement.status = AnnouncementStatus.ARCHIVED.value
    announcement.archived_at = datetime.now(UTC)
    announcement.updated_by_id = ctx.user_id
    await session.flush()

    await audit(
        session, ctx,
        action="ANNOUNCEMENT_ARCHIVED",
        entity_type="announcement",
        entity_id=announcement.id,
        summary=f"Announcement {announcement.title!r} archived",
        before=before,
        after=_snap(announcement),
    )
    return announcement


async def delete(
    session: AsyncSession,
    ctx: RequestContext,
    announcement: Announcement,
    version: int,
) -> None:
    if announcement.status not in (
        AnnouncementStatus.DRAFT.value,
        AnnouncementStatus.SCHEDULED.value,
    ):
        raise InvalidRequestError(
            "Only draft or scheduled announcements can be deleted.",
            code="ANNOUNCEMENT_NOT_DELETABLE",
        )
    if announcement.version != version:
        raise StaleResourceError()

    before = _snap(announcement)
    announcement.deleted_at = datetime.now(UTC)
    announcement.updated_by_id = ctx.user_id
    await session.flush()

    await audit(
        session, ctx,
        action="ANNOUNCEMENT_DELETED",
        entity_type="announcement",
        entity_id=announcement.id,
        summary=f"Announcement {announcement.title!r} deleted",
        before=before,
    )


async def preview(
    session: AsyncSession,
    ctx: RequestContext,
    targets: list,
) -> dict[str, Any]:
    if ctx.school_id is None or ctx.organization_id is None:
        raise InvalidRequestError("No school context is set for this request.")
    validated = await validate_targets(
        session,
        school_id=ctx.school_id,
        organization_id=ctx.organization_id,
        targets=targets,
    )
    return await preview_audience(
        session,
        organization_id=ctx.organization_id,
        school_id=ctx.school_id,
        targets=validated,
    )


# ---------------------------------------------------------------------------
# Worker entry points (outbox handlers; tenant context already bound)
# ---------------------------------------------------------------------------


async def publish_scheduled_from_event(
    session: AsyncSession,
    announcement_id: str,
    payload: dict[str, Any],
    envelope: dict[str, Any],
) -> int:
    announcement = await _get_announcement_by_id(session, announcement_id)
    if announcement is None:
        return 0
    if announcement.status != AnnouncementStatus.SCHEDULED.value:
        return 0
    expected_raw = payload.get("scheduled_at")
    if expected_raw and announcement.scheduled_at is not None:
        expected = datetime.fromisoformat(str(expected_raw).replace("Z", "+00:00"))
        if _ensure_aware(announcement.scheduled_at) != _ensure_aware(expected):
            # A newer schedule superseded this event.
            return 0
    now = datetime.now(UTC)
    if announcement.scheduled_at is not None and _ensure_aware(announcement.scheduled_at) > now:
        raise RuntimeError("Scheduled announcement is not due yet")
    ctx = _worker_context(envelope, announcement)
    await _publish_now(session, ctx, announcement)
    return 1


async def expire_from_event(
    session: AsyncSession,
    announcement_id: str,
    payload: dict[str, Any],
    envelope: dict[str, Any],
) -> int:
    announcement = await _get_announcement_by_id(session, announcement_id)
    if announcement is None:
        return 0
    if announcement.status != AnnouncementStatus.PUBLISHED.value:
        return 0
    if announcement.expires_at is None:
        return 0
    now = datetime.now(UTC)
    expires_at = _ensure_aware(announcement.expires_at)
    if expires_at > now:
        raise RuntimeError("Expiry time not reached")
    before = _snap(announcement)
    announcement.status = AnnouncementStatus.EXPIRED.value
    await session.flush()
    ctx = _worker_context(envelope, announcement)
    await audit(
        session, ctx,
        action="ANNOUNCEMENT_EXPIRED",
        entity_type="announcement",
        entity_id=announcement.id,
        summary=f"Announcement {announcement.title!r} expired",
        before=before,
        after=_snap(announcement),
    )
    return 1
