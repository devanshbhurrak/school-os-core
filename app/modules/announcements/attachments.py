"""Announcement attachments — reuses the existing documents module.

Files stay in private object storage; PostgreSQL holds metadata only. Upload
URLs and download URLs require announcement authorization and school scoping.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext
from app.core.errors import InvalidRequestError, NotFoundError
from app.modules.announcements import repository as announcements_repo
from app.modules.announcements.audience import can_view_announcement
from app.modules.documents import service as documents_service
from app.modules.documents.enums import DocumentEntityType, DocumentStatus, DocumentType
from app.modules.documents.models import Document
from app.modules.documents.schemas import DocumentUploadRequest

_ENTITY_TYPE = DocumentEntityType.ANNOUNCEMENT.value
_DOCUMENT_TYPE = DocumentType.ATTACHMENT.value


async def _get_announcement(session: AsyncSession, ctx: RequestContext, announcement_id: str):
    if ctx.school_id is None:
        raise NotFoundError("The announcement was not found.", code="ANNOUNCEMENT_NOT_FOUND")
    announcement = await announcements_repo.get_by_id(session, ctx.school_id, announcement_id)
    if announcement is None:
        raise NotFoundError("The announcement was not found.", code="ANNOUNCEMENT_NOT_FOUND")
    return announcement


async def list_attachments(
    session: AsyncSession, ctx: RequestContext, announcement_id: str
) -> list[Document]:
    announcement = await _get_announcement(session, ctx, announcement_id)
    if not await can_view_announcement(session, ctx, announcement):
        raise NotFoundError("The announcement was not found.", code="ANNOUNCEMENT_NOT_FOUND")
    rows = list((await session.scalars(
        select(Document).where(
            Document.school_id == announcement.school_id,
            Document.organization_id == announcement.organization_id,
            Document.entity_type == _ENTITY_TYPE,
            Document.entity_id == announcement.id,
            Document.status == DocumentStatus.CONFIRMED.value,
            Document.deleted_at.is_(None),
        ).order_by(Document.created_at.asc())
    )).all())
    return rows


async def request_upload(
    session: AsyncSession,
    ctx: RequestContext,
    announcement_id: str,
    *,
    original_filename: str,
    mime_type: str,
    file_size: int,
):
    announcement = await _get_announcement(session, ctx, announcement_id)
    if not ctx.has_permission("announcements.announcement.update"):
        raise InvalidRequestError(
            "You do not have permission to attach files to this announcement.",
            code="ANNOUNCEMENT_ATTACHMENT_FORBIDDEN",
        )
    if announcement.status in ("PUBLISHED", "EXPIRED", "ARCHIVED"):
        raise InvalidRequestError(
            "Attachments can only be added to draft or scheduled announcements.",
            code="ANNOUNCEMENT_NOT_EDITABLE",
        )
    payload = DocumentUploadRequest(
        entity_type=_ENTITY_TYPE,
        entity_id=announcement.id,
        document_type=_DOCUMENT_TYPE,
        original_filename=original_filename,
        mime_type=mime_type,
        file_size=file_size,
    )
    return await documents_service.request_upload(session, ctx, payload)


async def confirm_upload(
    session: AsyncSession, ctx: RequestContext, announcement_id: str, document_id: str
) -> Document:
    await _get_announcement(session, ctx, announcement_id)
    doc = await _get_attachment(session, ctx, announcement_id, document_id)
    return await documents_service.confirm_upload(session, ctx, doc.id)


async def _get_attachment(
    session: AsyncSession, ctx: RequestContext, announcement_id: str, document_id: str
) -> Document:
    if ctx.school_id is None:
        raise NotFoundError("The attachment was not found.", code="DOCUMENT_NOT_FOUND")
    doc = await session.scalar(
        select(Document).where(
            Document.id == document_id,
            Document.school_id == ctx.school_id,
            Document.organization_id == ctx.organization_id,
            Document.entity_type == _ENTITY_TYPE,
            Document.entity_id == announcement_id,
            Document.deleted_at.is_(None),
            Document.status != DocumentStatus.DELETED.value,
        )
    )
    if doc is None:
        raise NotFoundError("The attachment was not found.", code="DOCUMENT_NOT_FOUND")
    return doc


async def download_url(
    session: AsyncSession, ctx: RequestContext, announcement_id: str, document_id: str
) -> dict:
    announcement = await _get_announcement(session, ctx, announcement_id)
    if not await can_view_announcement(session, ctx, announcement):
        raise NotFoundError("The announcement was not found.", code="ANNOUNCEMENT_NOT_FOUND")
    doc = await _get_attachment(session, ctx, announcement_id, document_id)
    if doc.status != DocumentStatus.CONFIRMED.value:
        raise InvalidRequestError(
            "The attachment is not ready for download.",
            code="DOCUMENT_NOT_CONFIRMED",
        )
    # Reuse storage signing and audit from the documents service.
    return await documents_service.get_download_url(session, ctx, doc.id)


async def remove_attachment(
    session: AsyncSession, ctx: RequestContext, announcement_id: str, document_id: str
) -> None:
    announcement = await _get_announcement(session, ctx, announcement_id)
    if not ctx.has_permission("announcements.announcement.update"):
        raise InvalidRequestError(
            "You do not have permission to remove attachments.",
            code="ANNOUNCEMENT_ATTACHMENT_FORBIDDEN",
        )
    if announcement.status in ("PUBLISHED", "EXPIRED", "ARCHIVED"):
        raise InvalidRequestError(
            "Attachments can only be removed from draft or scheduled announcements.",
            code="ANNOUNCEMENT_NOT_EDITABLE",
        )
    doc = await _get_attachment(session, ctx, announcement_id, document_id)
    await documents_service.delete_document(session, ctx, doc.id)
