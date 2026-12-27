"""Announcement routes."""
from __future__ import annotations

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field

from app.core.authz import require
from app.core.context import RequestContext
from app.core.pagination import CursorPage, CursorParams
from app.db.session import SessionDep
from app.modules.announcements import attachments, repository, service
from app.modules.announcements.audience import is_manager
from app.modules.announcements.enums import AnnouncementPriority, AnnouncementStatus
from app.modules.announcements.permissions import (
    P_ANNOUNCEMENT_ARCHIVE,
    P_ANNOUNCEMENT_AUDIENCE,
    P_ANNOUNCEMENT_CREATE,
    P_ANNOUNCEMENT_DELETE,
    P_ANNOUNCEMENT_LIST,
    P_ANNOUNCEMENT_PUBLISH,
    P_ANNOUNCEMENT_READ,
    P_ANNOUNCEMENT_SCHEDULE,
    P_ANNOUNCEMENT_UPDATE,
)
from app.modules.announcements.schemas import (
    AnnouncementAudiencePreview,
    AnnouncementAudiencePreviewRequest,
    AnnouncementCreate,
    AnnouncementFeedItem,
    AnnouncementPublish,
    AnnouncementRead,
    AnnouncementSchedule,
    AnnouncementUpdate,
)
from app.modules.documents.schemas import (
    DocumentDownloadResponse,
    DocumentRead,
    DocumentUploadResponse,
)

router = APIRouter(prefix="/announcements", tags=["announcements"])


class AnnouncementArchive(BaseModel):
    version: int = Field(ge=1)


class AnnouncementDelete(BaseModel):
    version: int = Field(ge=1)


class AnnouncementAttachmentUpload(BaseModel):
    original_filename: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(min_length=1, max_length=100)
    file_size: int = Field(gt=0)


@router.get("", response_model=CursorPage[AnnouncementRead])
async def list_announcements(
    params: CursorParams = Depends(),
    status: AnnouncementStatus | None = None,
    priority: AnnouncementPriority | None = None,
    ctx: RequestContext = Depends(require(P_ANNOUNCEMENT_LIST)),
    session: SessionDep = None,
):
    if ctx.school_id is None:
        return CursorPage(items=[], next_cursor=None, has_more=False)
    if is_manager(ctx):
        return await repository.list_announcements(
            session, ctx.school_id, params, status=status, priority=priority
        )
    return await repository.list_visible_for_user(
        session, ctx.school_id, ctx.user_id, params, status=status, priority=priority
    )


@router.get("/feed", response_model=CursorPage[AnnouncementFeedItem])
async def list_announcement_feed(
    params: CursorParams = Depends(),
    ctx: RequestContext = Depends(require(P_ANNOUNCEMENT_LIST)),
    session: SessionDep = None,
):
    if ctx.school_id is None:
        return CursorPage(items=[], next_cursor=None, has_more=False)
    return await repository.list_feed(session, ctx.school_id, params, user_id=ctx.user_id)


@router.post("/audience/preview", response_model=AnnouncementAudiencePreview)
async def preview_announcement_audience(
    data: AnnouncementAudiencePreviewRequest,
    ctx: RequestContext = Depends(require(P_ANNOUNCEMENT_AUDIENCE)),
    session: SessionDep = None,
):
    return await service.preview(session, ctx, data.targets)


@router.get("/{announcement_id}", response_model=AnnouncementRead)
async def get_announcement(
    announcement_id: str,
    ctx: RequestContext = Depends(require(P_ANNOUNCEMENT_READ)),
    session: SessionDep = None,
):
    return await service.get_visible(session, ctx, announcement_id)


@router.post("", response_model=AnnouncementRead, status_code=status.HTTP_201_CREATED)
async def create_announcement(
    data: AnnouncementCreate,
    ctx: RequestContext = Depends(require(P_ANNOUNCEMENT_CREATE)),
    session: SessionDep = None,
):
    obj = await service.create(session, ctx, data)
    return await service.get_owned(session, ctx, obj.id)


@router.patch("/{announcement_id}", response_model=AnnouncementRead)
async def update_announcement(
    announcement_id: str,
    data: AnnouncementUpdate,
    ctx: RequestContext = Depends(require(P_ANNOUNCEMENT_UPDATE)),
    session: SessionDep = None,
):
    obj = await service.get_owned(session, ctx, announcement_id)
    await service.update(session, ctx, obj, data)
    return await service.get_owned(session, ctx, announcement_id)


@router.post("/{announcement_id}/publish", response_model=AnnouncementRead)
async def publish_announcement(
    announcement_id: str,
    data: AnnouncementPublish,
    ctx: RequestContext = Depends(require(P_ANNOUNCEMENT_PUBLISH)),
    session: SessionDep = None,
):
    obj = await service.get_owned(session, ctx, announcement_id)
    await service.publish(session, ctx, obj, data)
    return await service.get_owned(session, ctx, announcement_id)


@router.post("/{announcement_id}/schedule", response_model=AnnouncementRead)
async def schedule_announcement(
    announcement_id: str,
    data: AnnouncementSchedule,
    ctx: RequestContext = Depends(require(P_ANNOUNCEMENT_SCHEDULE)),
    session: SessionDep = None,
):
    obj = await service.get_owned(session, ctx, announcement_id)
    await service.schedule(session, ctx, obj, data.scheduled_at, data.version)
    return await service.get_owned(session, ctx, announcement_id)


@router.post("/{announcement_id}/archive", response_model=AnnouncementRead)
async def archive_announcement(
    announcement_id: str,
    data: AnnouncementArchive,
    ctx: RequestContext = Depends(require(P_ANNOUNCEMENT_ARCHIVE)),
    session: SessionDep = None,
):
    obj = await service.get_owned(session, ctx, announcement_id)
    await service.archive(session, ctx, obj, data.version)
    return await service.get_owned(session, ctx, announcement_id)


@router.delete("/{announcement_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_announcement(
    announcement_id: str,
    data: AnnouncementDelete,
    ctx: RequestContext = Depends(require(P_ANNOUNCEMENT_DELETE)),
    session: SessionDep = None,
):
    obj = await service.get_owned(session, ctx, announcement_id)
    await service.delete(session, ctx, obj, data.version)


# ---------------------------------------------------------------------------
# Attachments (documents module storage, announcement authorization)
# ---------------------------------------------------------------------------


@router.get("/{announcement_id}/attachments", response_model=list[DocumentRead])
async def list_announcement_attachments(
    announcement_id: str,
    ctx: RequestContext = Depends(require(P_ANNOUNCEMENT_READ)),
    session: SessionDep = None,
):
    docs = await attachments.list_attachments(session, ctx, announcement_id)
    return [DocumentRead.model_validate(d) for d in docs]


@router.post(
    "/{announcement_id}/attachments/upload-url",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def request_attachment_upload_url(
    announcement_id: str,
    data: AnnouncementAttachmentUpload,
    ctx: RequestContext = Depends(require(P_ANNOUNCEMENT_UPDATE)),
    session: SessionDep = None,
):
    return await attachments.request_upload(
        session,
        ctx,
        announcement_id,
        original_filename=data.original_filename,
        mime_type=data.mime_type,
        file_size=data.file_size,
    )


@router.post("/{announcement_id}/attachments/{document_id}/confirm", response_model=DocumentRead)
async def confirm_attachment_upload(
    announcement_id: str,
    document_id: str,
    ctx: RequestContext = Depends(require(P_ANNOUNCEMENT_UPDATE)),
    session: SessionDep = None,
):
    doc = await attachments.confirm_upload(session, ctx, announcement_id, document_id)
    return DocumentRead.model_validate(doc)


@router.get(
    "/{announcement_id}/attachments/{document_id}/download-url",
    response_model=DocumentDownloadResponse,
)
async def get_attachment_download_url(
    announcement_id: str,
    document_id: str,
    ctx: RequestContext = Depends(require(P_ANNOUNCEMENT_READ)),
    session: SessionDep = None,
):
    return await attachments.download_url(session, ctx, announcement_id, document_id)


@router.delete(
    "/{announcement_id}/attachments/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_announcement_attachment(
    announcement_id: str,
    document_id: str,
    ctx: RequestContext = Depends(require(P_ANNOUNCEMENT_UPDATE)),
    session: SessionDep = None,
):
    await attachments.remove_attachment(session, ctx, announcement_id, document_id)
