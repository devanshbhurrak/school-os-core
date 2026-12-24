"""Shared write guards and locking for academic-year-dependent records.

Every dependent write takes a row-level ``FOR SHARE`` lock on its academic year.
Lifecycle transitions take ``FOR UPDATE`` on the same year row, so dependent
writes and closing/archival serialize on that row.

Closing semantics:
* New operational/config records are rejected while ``CLOSING``.
* Updates to existing records are allowed while ``CLOSING`` (closure
  resolution work), and still rejected while ``ARCHIVED``.
* ``ARCHIVED`` rejects every ordinary write.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError
from app.modules.academic.enums import AcademicYearStatus
from app.modules.academic.models import AcademicYear


async def _lock_year(
    session: AsyncSession, school_id: str, academic_year_id: str
) -> AcademicYear | None:
    stmt = (
        select(AcademicYear)
        .where(
            AcademicYear.id == academic_year_id,
            AcademicYear.school_id == school_id,
            AcademicYear.deleted_at.is_(None),
        )
        .with_for_update(read=True)  # PostgreSQL FOR SHARE
    )
    return (await session.scalars(stmt)).first()


async def ensure_year_accepts_new_records(
    session: AsyncSession, school_id: str, academic_year_id: str
) -> AcademicYear | None:
    """Lock the year and reject new records when CLOSING or ARCHIVED."""
    year = await _lock_year(session, school_id, academic_year_id)
    if year is None:
        return None
    if year.status == AcademicYearStatus.ARCHIVED.value:
        raise ConflictError(
            "This academic year is archived and cannot be modified.",
            code="ACADEMIC_YEAR_ARCHIVED",
            details={"academic_year_id": year.id},
        )
    if year.status == AcademicYearStatus.CLOSING.value:
        raise ConflictError(
            "This academic year is closing and does not accept new records or structural changes.",
            code="ACADEMIC_YEAR_CLOSING",
            details={"academic_year_id": year.id, "status": year.status},
        )
    return year


async def ensure_year_allows_changes(
    session: AsyncSession, school_id: str, academic_year_id: str
) -> AcademicYear | None:
    """Lock the year and allow resolution changes unless ARCHIVED."""
    year = await _lock_year(session, school_id, academic_year_id)
    if year is None:
        return None
    if year.status == AcademicYearStatus.ARCHIVED.value:
        raise ConflictError(
            "This academic year is archived and cannot be modified.",
            code="ACADEMIC_YEAR_ARCHIVED",
            details={"academic_year_id": year.id},
        )
    return year
