from enum import StrEnum


class NotificationType(StrEnum):
    ANNOUNCEMENT = "ANNOUNCEMENT"
    ATTENDANCE = "ATTENDANCE"
    AUTOMATION = "AUTOMATION"
    ENROLLMENT = "ENROLLMENT"
    SYSTEM = "SYSTEM"


class NotificationChannel(StrEnum):
    INAPP = "INAPP"
    EMAIL = "EMAIL"
    SMS = "SMS"


class DeliveryStatus(StrEnum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    SENT = "SENT"
    RETRYING = "RETRYING"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    DEAD_LETTERED = "DEAD_LETTERED"
