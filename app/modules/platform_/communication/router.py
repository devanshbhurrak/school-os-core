"""Platform communication oversight routes — read-only, platform-only.

Exposes configuration status, delivery health summaries and school-level
operational counts. Never returns announcement bodies, student data, recipient
identities or provider credentials. School staff manage communication in the
school portal.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from app.core.authz import require
from app.core.config import get_settings
from app.core.context import RequestContext
from app.db.session import SessionDep
from app.modules.announcements.models import Announcement, AnnouncementRecipient
from app.modules.notifications.models import Notification, NotificationDelivery
from app.modules.platform_.communication.permissions import P_PLATFORM_COMMUNICATION_READ
from app.modules.platform_.communication.schemas import (
    CommunicationOverview,
    DeliveryHealth,
    OutboxHealth,
    ProviderStatus,
    SchoolCommunicationSummary,
)
from app.modules.platform_.models import OutboxEvent

router = APIRouter(prefix="/platform/communication", tags=["platform"])


async def _outbox_health(session) -> OutboxHealth:
    rows = (await session.execute(
        select(OutboxEvent.status, func.count()).group_by(OutboxEvent.status)
    )).all()
    counts = {status: int(n) for status, n in rows}
    dead = int((await session.scalar(
        select(func.count()).select_from(OutboxEvent).where(
            OutboxEvent.status == "FAILED",
            OutboxEvent.next_attempt_at.is_(None),
        )
    )) or 0)
    return OutboxHealth(
        pending=counts.get("PENDING", 0),
        processing=counts.get("PROCESSING", 0),
        sent=counts.get("SENT", 0),
        failed=counts.get("FAILED", 0),
        dead_lettered=dead,
    )


async def _delivery_health(session) -> DeliveryHealth:
    rows = (await session.execute(
        select(NotificationDelivery.channel, NotificationDelivery.status, func.count())
        .group_by(NotificationDelivery.channel, NotificationDelivery.status)
    )).all()
    totals: dict[str, int] = {}
    by_channel: dict[str, dict[str, int]] = {}
    for channel, status, count in rows:
        by_channel.setdefault(channel, {})[status] = int(count)
        totals[status] = totals.get(status, 0) + int(count)
    return DeliveryHealth(
        pending=totals.get("PENDING", 0),
        processing=totals.get("PROCESSING", 0),
        sent=totals.get("SENT", 0),
        retrying=totals.get("RETRYING", 0),
        failed=totals.get("FAILED", 0),
        skipped=totals.get("SKIPPED", 0),
        dead_lettered=totals.get("DEAD_LETTERED", 0),
        by_channel=by_channel,
    )


@router.get("/overview", response_model=CommunicationOverview)
async def communication_overview(
    ctx: RequestContext = Depends(require(P_PLATFORM_COMMUNICATION_READ)),
    session: SessionDep = None,
) -> CommunicationOverview:
    assert ctx.is_platform_admin or ctx.user_id
    settings = get_settings()
    notifications_total = int(
        (await session.scalar(select(func.count()).select_from(Notification))) or 0
    )
    return CommunicationOverview(
        providers=ProviderStatus(
            email_configured=settings.email_provider_configured,
            sms_configured=settings.sms_provider_configured,
        ),
        outbox=await _outbox_health(session),
        deliveries=await _delivery_health(session),
        notifications_total=notifications_total,
    )


@router.get("/schools/{school_id}/summary", response_model=SchoolCommunicationSummary)
async def school_communication_summary(
    school_id: str,
    ctx: RequestContext = Depends(require(P_PLATFORM_COMMUNICATION_READ)),
    session: SessionDep = None,
) -> SchoolCommunicationSummary:
    """Read-only operational counts for one school (platform admin drill-down)."""
    assert ctx.is_platform_admin or ctx.user_id
    if not ctx.is_platform_admin or ctx.school_id != school_id:
        # Fail closed: the platform admin must explicitly select this school
        # via X-School-ID so tenant RLS context is bound server-side.
        from app.core.errors import NotFoundError

        raise NotFoundError("The school was not found.", code="SCHOOL_NOT_FOUND")

    status_rows = (await session.execute(
        select(Announcement.status, func.count())
        .where(Announcement.school_id == school_id, Announcement.deleted_at.is_(None))
        .group_by(Announcement.status)
    )).all()
    announcements_by_status = {status: int(n) for status, n in status_rows}

    recipients = int((await session.scalar(
        select(func.count()).select_from(AnnouncementRecipient).where(
            AnnouncementRecipient.school_id == school_id
        )
    )) or 0)
    notifications_total = int((await session.scalar(
        select(func.count()).select_from(Notification).where(
            Notification.school_id == school_id
        )
    )) or 0)
    delivery_rows = (await session.execute(
        select(NotificationDelivery.status, func.count())
        .where(NotificationDelivery.school_id == school_id)
        .group_by(NotificationDelivery.status)
    )).all()
    deliveries_by_status = {status: int(n) for status, n in delivery_rows}

    return SchoolCommunicationSummary(
        school_id=school_id,
        announcements_by_status=announcements_by_status,
        recipients_snapshotted=recipients,
        notifications_total=notifications_total,
        deliveries_by_status=deliveries_by_status,
    )
