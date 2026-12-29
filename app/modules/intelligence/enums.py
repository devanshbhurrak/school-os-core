from enum import StrEnum


class ReportCategory(StrEnum):
    OPERATIONAL = "OPERATIONAL"
    ATTENDANCE = "ATTENDANCE"
    ENROLLMENT = "ENROLLMENT"
    HR = "HR"
    COMMUNICATION = "COMMUNICATION"
    OPERATIONS = "OPERATIONS"
    DATA_QUALITY = "DATA_QUALITY"


class InsightSeverity(StrEnum):
    INFO = "INFO"
    WARNING = "WARNING"
