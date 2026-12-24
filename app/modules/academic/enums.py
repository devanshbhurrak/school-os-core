"""Academic domain lifecycle enums."""
from __future__ import annotations

from enum import StrEnum


class AcademicYearStatus(StrEnum):
    """Explicit academic-year lifecycle.

    Allowed transitions only:

        PLANNED -> ACTIVE -> CLOSING -> ARCHIVED

    ``status = ACTIVE`` is the authoritative current-year state. The legacy
    ``is_current`` column is a derived compatibility field and must always equal
    ``status == ACTIVE``.
    """

    PLANNED = "PLANNED"
    ACTIVE = "ACTIVE"
    CLOSING = "CLOSING"
    ARCHIVED = "ARCHIVED"


class AcademicTermStatus(StrEnum):
    ACTIVE = "ACTIVE"
    CLOSED = "CLOSED"


class AcademicClassStatus(StrEnum):
    ACTIVE = "ACTIVE"
    ARCHIVED = "ARCHIVED"


class SubjectType(StrEnum):
    CORE = "CORE"
    OPTIONAL = "OPTIONAL"
    ELECTIVE = "ELECTIVE"
    PRACTICAL = "PRACTICAL"
    CO_CURRICULAR = "CO_CURRICULAR"
    ACTIVITY = "ACTIVITY"


class SubjectStatus(StrEnum):
    ACTIVE = "ACTIVE"
    ARCHIVED = "ARCHIVED"


class CohortStatus(StrEnum):
    ACTIVE = "ACTIVE"
    ARCHIVED = "ARCHIVED"
