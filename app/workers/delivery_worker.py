"""Notification delivery worker (Phase 5).

Claims due `notification_deliveries` rows in one short transaction, calls the
configured external provider outside the database transaction, then records the
attempt and outcome in a new transaction.

Reliability:
* Claim uses `claim_notification_deliveries` (SECURITY DEFINER, SKIP LOCKED) so
  multiple replicas never process the same delivery concurrently.
* Attempts are bounded; failures use exponential backoff and dead-letter after
  `delivery_max_attempts`.
* Provider calls have a timeout and idempotency key.
* A provider outage never touches announcements or notifications: delivery rows
  are separate from the published domain state.

Run:
    make delivery-worker
    python -m app.workers.delivery_worker --once
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import socket
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, text

from app.core.config import get_settings
from app.db.rls import clear_principal_identity, set_tenant_context
from app.db.session import async_session_factory
from app.db.types import gen_ulid
from app.modules.iam.models import User
from app.modules.notifications.models import (
    NotificationDelivery,
    NotificationDeliveryAttempt,
)
from app.workers.providers import (
    DeliveryResult,
    OutboundMessage,
    default_providers,
)

logger = logging.getLogger(__name__)

WORKER_ID = f"delivery:{socket.gethostname()}:{os.getpid()}"


def _backoff(attempts: int, base: float) -> timedelta:
    delay = min(base * (2 ** max(0, attempts - 1)), 3600.0)
    return timedelta(seconds=delay)


async def _claim_batch(worker_id: str, batch_size: int, lock_timeout: int) -> list[dict[str, Any]]:
    async with async_session_factory() as session, session.begin():
        rows = (await session.execute(
            text(
                "SELECT * FROM claim_notification_deliveries(:worker, :limit, :lock_timeout)"
            ),
            {
                "worker": worker_id,
                "limit": batch_size,
                "lock_timeout": lock_timeout,
            },
        )).mappings().all()
        return [dict(r) for r in rows]


async def _contact_addresses(user_ids: list[str]) -> dict[str, dict[str, str | None]]:
    if not user_ids:
        return {}
    async with async_session_factory() as session:
        rows = (await session.execute(
            select(User.id, User.email, User.phone).where(User.id.in_(user_ids))
        )).all()
        return {uid: {"email": email, "phone": phone} for uid, email, phone in rows}


async def _record_outcome(
    claimed: dict[str, Any],
    *,
    status: str,
    result: DeliveryResult | None = None,
    error: str | None = None,
    http_status: int | None = None,
    duration_ms: int | None = None,
) -> None:
    settings = get_settings()
    org_id = claimed["organization_id"]
    school_id = claimed["school_id"]
    async with async_session_factory() as session, session.begin():
        await set_tenant_context(session, organization_id=org_id, school_id=school_id)
        await clear_principal_identity(session)
        delivery = await session.scalar(
            select(NotificationDelivery)
            .where(NotificationDelivery.id == claimed["id"])
            .with_for_update()
        )
        if delivery is None:
            return
        now = datetime.now(UTC)
        delivery.attempts += 1
        attempt_number = delivery.attempts
        delivery.locked_by = None
        delivery.locked_at = None
        if status == "SENT":
            delivery.status = "SENT"
            delivery.sent_at = now
            delivery.last_error = None
            delivery.next_attempt_at = None
        elif status == "SKIPPED":
            delivery.status = "SKIPPED"
            delivery.last_error = error
            delivery.next_attempt_at = None
        else:
            delivery.last_error = (error or "Delivery failed")[:2000]
            if attempt_number >= delivery.max_attempts:
                delivery.status = "DEAD_LETTERED"
                delivery.next_attempt_at = None
                logger.error(
                    "delivery_dead_lettered",
                    extra={
                        "delivery_id": delivery.id,
                        "channel": delivery.channel,
                        "attempts": attempt_number,
                    },
                )
            else:
                delivery.status = "RETRYING"
                delivery.next_attempt_at = now + _backoff(
                    attempt_number, settings.delivery_backoff_base_seconds
                )
        session.add(
            NotificationDeliveryAttempt(
                id=gen_ulid(),
                delivery_id=delivery.id,
                organization_id=delivery.organization_id,
                school_id=delivery.school_id,
                attempt_number=attempt_number,
                status=status,
                provider_name=result.provider_name if result else None,
                provider_message_id=result.message_id if result else None,
                http_status=http_status,
                error=(error or None),
                duration_ms=duration_ms,
            )
        )
        await session.flush()


async def run_once(
    *,
    providers: dict[str, Any] | None = None,
    batch_size: int | None = None,
) -> dict[str, int]:
    settings = get_settings()
    registry = providers if providers is not None else default_providers()
    claimed_rows = await _claim_batch(
        WORKER_ID,
        batch_size or settings.delivery_batch_size,
        settings.delivery_lock_timeout_seconds,
    )
    stats = {"claimed": len(claimed_rows), "sent": 0, "retried": 0, "dead": 0, "skipped": 0}
    if not claimed_rows:
        return stats

    contacts = await _contact_addresses([r["user_id"] for r in claimed_rows])

    for claimed in claimed_rows:
        channel = str(claimed["channel"])
        provider = registry.get(channel)
        if provider is None or not provider.is_configured():
            await _record_outcome(
                claimed, status="SKIPPED", error="provider_not_configured"
            )
            stats["skipped"] += 1
            continue

        contact = contacts.get(claimed["user_id"]) or {}
        address = contact.get("email") if channel == "EMAIL" else contact.get("phone")
        if not address:
            await _record_outcome(
                claimed, status="SKIPPED", error="missing_recipient_address"
            )
            stats["skipped"] += 1
            continue

        message = OutboundMessage(
            delivery_id=claimed["id"],
            to=str(address),
            title=str(claimed["title"]),
            body=claimed.get("body"),
            idempotency_key=str(claimed["idempotency_key"]),
            organization_id=str(claimed["organization_id"]),
            school_id=claimed.get("school_id"),
            notification_type=str(claimed["notification_type"]),
        )
        started = datetime.now(UTC)
        try:
            result = await provider.send(message)
            duration_ms = int((datetime.now(UTC) - started).total_seconds() * 1000)
            await _record_outcome(
                claimed,
                status="SENT",
                result=result,
                http_status=result.http_status,
                duration_ms=duration_ms,
            )
            stats["sent"] += 1
        except Exception as exc:
            duration_ms = int((datetime.now(UTC) - started).total_seconds() * 1000)
            await _record_outcome(
                claimed,
                status="FAILED",
                error=f"{type(exc).__name__}: {exc}",
                http_status=getattr(exc, "status_code", None),
                duration_ms=duration_ms,
            )
            if claimed["attempts"] + 1 >= claimed["max_attempts"]:
                stats["dead"] += 1
            else:
                stats["retried"] += 1
    return stats


async def run_forever() -> None:
    settings = get_settings()
    logger.info(
        "delivery_worker_start",
        extra={"worker": WORKER_ID, "interval": settings.delivery_poll_interval_seconds},
    )
    while True:
        try:
            stats = await run_once()
            if stats["claimed"]:
                logger.info("delivery_worker_pass", extra=stats)
        except Exception as exc:
            logger.error("delivery_worker_pass_failed", extra={"error": str(exc)})
        await asyncio.sleep(settings.delivery_poll_interval_seconds)


def main() -> None:
    parser = argparse.ArgumentParser(description="School OS notification delivery worker")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--batch-size", type=int, default=None)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    if args.once:
        stats = asyncio.run(run_once(batch_size=args.batch_size))
        print(stats)
    else:
        asyncio.run(run_forever())


if __name__ == "__main__":
    main()
