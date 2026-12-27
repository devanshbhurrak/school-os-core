"""Enumerations for School Operations domains."""
from __future__ import annotations

from enum import StrEnum


class EntityStatus(StrEnum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    ARCHIVED = "ARCHIVED"


class VehicleStatus(StrEnum):
    ACTIVE = "ACTIVE"
    MAINTENANCE = "MAINTENANCE"
    RETIRED = "RETIRED"
    INACTIVE = "INACTIVE"


class AssignmentStatus(StrEnum):
    ACTIVE = "ACTIVE"
    ENDED = "ENDED"
    CANCELLED = "CANCELLED"


# --- Library ----------------------------------------------------------------
class CopyStatus(StrEnum):
    AVAILABLE = "AVAILABLE"
    UNAVAILABLE = "UNAVAILABLE"
    LOST = "LOST"
    DAMAGED = "DAMAGED"
    RETIRED = "RETIRED"


class BorrowerType(StrEnum):
    STUDENT = "STUDENT"
    EMPLOYEE = "EMPLOYEE"


class LoanStatus(StrEnum):
    ACTIVE = "ACTIVE"
    RETURNED = "RETURNED"


class ReservationStatus(StrEnum):
    PENDING = "PENDING"
    FULFILLED = "FULFILLED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


# --- Inventory and assets ---------------------------------------------------
class StockDirection(StrEnum):
    IN = "IN"
    OUT = "OUT"


class StockMovementType(StrEnum):
    OPENING = "OPENING"
    RECEIPT = "RECEIPT"
    ISSUE = "ISSUE"
    RETURN = "RETURN"
    ADJUSTMENT = "ADJUSTMENT"
    TRANSFER = "TRANSFER"
    DAMAGE = "DAMAGE"
    LOSS = "LOSS"
    WRITE_OFF = "WRITE_OFF"


class AssetStatus(StrEnum):
    ACTIVE = "ACTIVE"
    IN_MAINTENANCE = "IN_MAINTENANCE"
    RETIRED = "RETIRED"
    DISPOSED = "DISPOSED"
    LOST = "LOST"


class AssetCondition(StrEnum):
    NEW = "NEW"
    GOOD = "GOOD"
    FAIR = "FAIR"
    POOR = "POOR"
    DAMAGED = "DAMAGED"


class AssetAssignmentStatus(StrEnum):
    ACTIVE = "ACTIVE"
    ENDED = "ENDED"


class AssetEventType(StrEnum):
    MAINTENANCE = "MAINTENANCE"
    CONDITION_CHANGE = "CONDITION_CHANGE"
    LOCATION_TRANSFER = "LOCATION_TRANSFER"
    RETIRED = "RETIRED"
    DISPOSED = "DISPOSED"
    LOST = "LOST"


# --- Hostel -----------------------------------------------------------------
class GenderPolicy(StrEnum):
    BOYS = "BOYS"
    GIRLS = "GIRLS"
    COED = "COED"


class BedStatus(StrEnum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    MAINTENANCE = "MAINTENANCE"


class AllocationStatus(StrEnum):
    ACTIVE = "ACTIVE"
    ENDED = "ENDED"
