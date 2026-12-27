"""Document business logic (Phase 3: size + MIME hardened)."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.context import RequestContext
from app.core.errors import (
    FileTooLargeError,
    ForbiddenError,
    InvalidRequestError,
    NotFoundError,
    RequestTimeoutError,
)
from app.core.pagination import CursorPage
from app.db.types import gen_ulid
from app.modules.documents import repository
from app.modules.documents.enums import DocumentStatus
from app.modules.documents.models import Document
from app.modules.documents.schemas import (
    DocumentDownloadResponse,
    DocumentListParams,
    DocumentUploadRequest,
    DocumentUploadResponse,
)
from app.modules.documents.storage import (
    detect_mime,
    generate_download_url,
    generate_upload_url,
    get_object_bytes,
    head_object_info,
)
from app.modules.platform_.audit.service import audit

_SNAPSHOT_FIELDS = ["original_filename", "document_type", "entity_type", "entity_id", "status"]


def _document_snapshot(doc: Document) -> dict:
    return {field: getattr(doc, field) for field in _SNAPSHOT_FIELDS}


async def request_upload(
    session: AsyncSession, ctx: RequestContext, payload: DocumentUploadRequest
) -> DocumentUploadResponse:
    if ctx.school_id is None:
        raise InvalidRequestError("No school context is set for this request.")

    # A2: enforce max file size at pre-signed URL generation time.
    settings = get_settings()
    declared_size = payload.file_size
    if declared_size > settings.max_upload_size_bytes:
        raise FileTooLargeError(
            f"File is too large ({declared_size} bytes). "
            f"Maximum allowed is {settings.max_upload_size_bytes} bytes.",
            details={"max_bytes": settings.max_upload_size_bytes, "actual_bytes": declared_size},
        )
    if payload.mime_type not in settings.allowed_mime_types:
        raise InvalidRequestError(
            f"MIME type {payload.mime_type!r} is not allowed."
        )

    if payload.entity_type == "ANNOUNCEMENT":
        from sqlalchemy import select as _select

        from app.modules.announcements.models import Announcement

        exists = await session.scalar(
            _select(Announcement.id).where(
                Announcement.id == payload.entity_id,
                Announcement.school_id == ctx.school_id,
                Announcement.organization_id == ctx.organization_id,
                Announcement.deleted_at.is_(None),
            )
        )
        if exists is None:
            raise NotFoundError(
                "The announcement was not found.", code="ANNOUNCEMENT_NOT_FOUND"
            )
        if not ctx.has_permission("announcements.announcement.update"):
            raise ForbiddenError(
                "You do not have permission to attach files to this announcement."
            )

    if payload.entity_type == "EMPLOYEE":
        from app.modules.hr.employees.documents import authorize_employee_entity
        from app.modules.hr.permissions import P_EMPLOYEE_DOCUMENT_CREATE

        await authorize_employee_entity(
            session,
            ctx,
            payload.entity_id,
            P_EMPLOYEE_DOCUMENT_CREATE,
            allow_archived=False,
        )

    doc_id = gen_ulid()
    storage_key = (
        f"{ctx.organization_id}/{ctx.school_id}/{payload.entity_type}"
        f"/{payload.entity_id}/{doc_id}/{payload.original_filename}"
    )
    doc = Document(
        id=doc_id,
        school_id=ctx.school_id,
        organization_id=ctx.organization_id,
        entity_type=payload.entity_type,
        entity_id=payload.entity_id,
        document_type=payload.document_type,
        original_filename=payload.original_filename,
        storage_key=storage_key,
        mime_type=payload.mime_type,
        file_size=payload.file_size,
        status=DocumentStatus.PENDING_UPLOAD.value,
        created_by_id=ctx.user_id,
    )
    await repository.create(session, doc)

    upload_url = generate_upload_url(storage_key, payload.mime_type)

    await audit(
        session, ctx,
        action="DOCUMENT_UPLOAD_REQUESTED",
        entity_type="document",
        entity_id=doc.id,
        summary=f"Upload requested for {payload.original_filename!r}",
        after=_document_snapshot(doc),
    )
    if payload.entity_type == "EMPLOYEE":
        await audit(
            session, ctx,
            action="EMPLOYEE_DOCUMENT_UPLOAD_REQUESTED",
            entity_type="employee",
            entity_id=payload.entity_id,
            summary="Employee document upload requested",
            after={"document_id": doc.id, "document_type": doc.document_type},
        )

    return DocumentUploadResponse(id=doc.id, upload_url=upload_url, storage_key=storage_key)


async def confirm_upload(session: AsyncSession, ctx: RequestContext, document_id: str) -> Document:
    if ctx.school_id is None:
        raise InvalidRequestError("No school context is set for this request.")

    doc = await repository.get_by_id(session, ctx.school_id, document_id, organization_id=ctx.organization_id)
    if doc is None:
        raise NotFoundError("The document was not found.", code="DOCUMENT_NOT_FOUND")

    if doc.entity_type == "EMPLOYEE":
        from app.modules.hr.employees.documents import authorize_employee_entity
        from app.modules.hr.permissions import P_EMPLOYEE_DOCUMENT_CREATE

        await authorize_employee_entity(
            session, ctx, doc.entity_id, P_EMPLOYEE_DOCUMENT_CREATE
        )

    if doc.status != DocumentStatus.PENDING_UPLOAD.value:
        raise InvalidRequestError("Document is not pending upload.")

    # A2 + A4: HEAD the object with a bounded timeout; reject oversize.
    settings = get_settings()
    try:
        info = await asyncio.to_thread(
            head_object_info, doc.storage_key,
            settings.document_confirm_timeout_seconds,
        )
    except TimeoutError as exc:
        raise RequestTimeoutError(
            "Storage verification timed out. Please retry."
        ) from exc
    if info is None:
        raise InvalidRequestError("The file has not been uploaded to storage yet.")
    if info.size_bytes > settings.max_upload_size_bytes:
        raise FileTooLargeError(
            f"Uploaded file is too large ({info.size_bytes} bytes). "
            f"Maximum allowed is {settings.max_upload_size_bytes} bytes.",
            details={"max_bytes": settings.max_upload_size_bytes, "actual_bytes": info.size_bytes},
        )

    # A2: validate magic bytes — reject spoofed extensions (.exe renamed .pdf).
    try:
        sample = await asyncio.to_thread(get_object_bytes, doc.storage_key)
    except TimeoutError as exc:
        raise RequestTimeoutError(
            "Storage verification timed out. Please retry."
        ) from exc
    except Exception:
        sample = b""
    if sample:
        sniffed = detect_mime(sample, doc.original_filename)
        if sniffed and sniffed not in settings.allowed_mime_types:
            raise InvalidRequestError(
                f"File content type {sniffed!r} does not match an allowed type. "
                "The file may be misnamed or disallowed."
            )
        # Cross-check: sniffed type must be compatible with declared type.
        if sniffed and doc.mime_type and sniffed != doc.mime_type:
            # Allow common aliases (jpeg/jpg, CSV text variants) to avoid
            # false rejections on benign files.
            _aliases = {
                "image/jpeg": {"image/jpeg", "image/jpg"},
                "text/csv": {"text/csv", "text/plain", "application/csv"},
                "text/plain": {"text/plain", "text/csv"},
            }
            permitted = _aliases.get(doc.mime_type, {doc.mime_type})
            if sniffed not in permitted:
                raise InvalidRequestError(
                    f"File content ({sniffed!r}) does not match declared type "
                    f"{doc.mime_type!r}."
                )

    before = _document_snapshot(doc)
    doc.status = DocumentStatus.CONFIRMED.value
    # Persist the verified size so listings never trust the client claim.
    doc.file_size = info.size_bytes
    doc.updated_by_id = ctx.user_id
    await session.flush()

    await audit(
        session, ctx,
        action="DOCUMENT_CONFIRMED",
        entity_type="document",
        entity_id=doc.id,
        summary=f"Document {doc.original_filename!r} confirmed",
        before=before,
        after=_document_snapshot(doc),
    )
    if doc.entity_type == "EMPLOYEE":
        await audit(
            session, ctx,
            action="EMPLOYEE_DOCUMENT_CONFIRMED",
            entity_type="employee",
            entity_id=doc.entity_id,
            summary="Employee document confirmed",
            after={"document_id": doc.id, "document_type": doc.document_type},
        )
    return doc


async def get_download_url(
    session: AsyncSession, ctx: RequestContext, document_id: str
) -> DocumentDownloadResponse:
    if ctx.school_id is None:
        raise InvalidRequestError("No school context is set for this request.")

    doc = await repository.get_by_id(session, ctx.school_id, document_id, organization_id=ctx.organization_id)
    if doc is None:
        raise NotFoundError("The document was not found.", code="DOCUMENT_NOT_FOUND")

    if doc.entity_type == "ANNOUNCEMENT":
        from app.modules.announcements import repository as announcements_repo
        from app.modules.announcements.audience import can_view_announcement

        announcement = await announcements_repo.get_by_id(session, ctx.school_id, doc.entity_id)
        if announcement is None or not await can_view_announcement(session, ctx, announcement):
            raise NotFoundError(
                "The document was not found.", code="DOCUMENT_NOT_FOUND"
            )

    if doc.entity_type == "EMPLOYEE":
        from app.modules.hr.employees.documents import authorize_employee_entity
        from app.modules.hr.permissions import P_EMPLOYEE_DOCUMENT_READ

        await authorize_employee_entity(
            session, ctx, doc.entity_id, P_EMPLOYEE_DOCUMENT_READ
        )

    url = generate_download_url(doc.storage_key, doc.original_filename)

    await audit(
        session, ctx,
        action="DOCUMENT_DOWNLOADED",
        entity_type="document",
        entity_id=doc.id,
        summary=f"Download URL generated for {doc.original_filename!r}",
    )
    if doc.entity_type == "EMPLOYEE":
        await audit(
            session, ctx,
            action="EMPLOYEE_DOCUMENT_DOWNLOADED",
            entity_type="employee",
            entity_id=doc.entity_id,
            summary="Employee document download URL generated",
            after={"document_id": doc.id, "document_type": doc.document_type},
        )

    return DocumentDownloadResponse(download_url=url, filename=doc.original_filename)


async def list_documents(
    session: AsyncSession, ctx: RequestContext, params: DocumentListParams
) -> CursorPage[Document]:
    if ctx.school_id is None:
        from app.core.pagination import CursorPage as CP
        return CP(items=[], next_cursor=None, has_more=False)
    from app.modules.hr.permissions import P_EMPLOYEE_DOCUMENT_LIST

    can_view_employee_docs = (
        ctx.effective_scope_for(P_EMPLOYEE_DOCUMENT_LIST.code) is not None
    )
    if params.entity_type == "EMPLOYEE":
        if not can_view_employee_docs:
            raise ForbiddenError(
                "Missing permission: hr.employee_document.list",
                code="EMPLOYEE_DOCUMENT_FORBIDDEN",
            )
        if params.entity_id:
            from app.modules.hr.employees.documents import authorize_employee_entity

            await authorize_employee_entity(
                session, ctx, params.entity_id, P_EMPLOYEE_DOCUMENT_LIST
            )
    exclude: tuple[str, ...] = () if can_view_employee_docs else ("EMPLOYEE",)
    return await repository.list_documents(
        session,
        ctx.school_id,
        params,
        organization_id=ctx.organization_id,
        exclude_entity_types=exclude,
    )


async def delete_document(
    session: AsyncSession, ctx: RequestContext, document_id: str
) -> None:
    if ctx.school_id is None:
        raise InvalidRequestError("No school context is set for this request.")

    doc = await repository.get_by_id(session, ctx.school_id, document_id, organization_id=ctx.organization_id)
    if doc is None:
        raise NotFoundError("The document was not found.", code="DOCUMENT_NOT_FOUND")

    if doc.entity_type == "EMPLOYEE":
        from app.modules.hr.employees.documents import authorize_employee_entity
        from app.modules.hr.permissions import P_EMPLOYEE_DOCUMENT_DELETE

        await authorize_employee_entity(
            session, ctx, doc.entity_id, P_EMPLOYEE_DOCUMENT_DELETE
        )

    before = _document_snapshot(doc)
    doc.status = DocumentStatus.DELETED.value
    doc.deleted_at = datetime.now(UTC)
    doc.updated_by_id = ctx.user_id
    await session.flush()

    await audit(
        session, ctx,
        action="DOCUMENT_DELETED",
        entity_type="document",
        entity_id=doc.id,
        summary=f"Document {doc.original_filename!r} deleted",
        before=before,
    )
    if doc.entity_type == "EMPLOYEE":
        await audit(
            session, ctx,
            action="EMPLOYEE_DOCUMENT_DELETED",
            entity_type="employee",
            entity_id=doc.entity_id,
            summary="Employee document deleted",
            before={"document_id": doc.id, "document_type": doc.document_type},
        )
