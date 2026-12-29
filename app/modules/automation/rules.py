"""Automation lifecycle, condition and schedule rules (pure, testable)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from app.core.clock import compute_next_run_at, is_valid_time
from app.core.errors import ConflictError, InvalidRequestError
from app.modules.automation.enums import (
    AutomationStatus,
    AutomationTriggerType,
    AutomationType,
    ScheduleFrequency,
)

ALLOWED_RECIPIENT_ROLES = ("SCHOOL_ADMIN", "PRINCIPAL", "ORG_ADMIN")
DEFAULT_RECIPIENT_ROLES = ["SCHOOL_ADMIN"]

LIFECYCLE_TRANSITIONS: dict[str, frozenset[str]] = {
    AutomationStatus.DRAFT.value: frozenset(
        {AutomationStatus.ACTIVE.value, AutomationStatus.ARCHIVED.value}
    ),
    AutomationStatus.ACTIVE.value: frozenset(
        {AutomationStatus.PAUSED.value, AutomationStatus.ARCHIVED.value}
    ),
    AutomationStatus.PAUSED.value: frozenset(
        {AutomationStatus.ACTIVE.value, AutomationStatus.ARCHIVED.value}
    ),
    AutomationStatus.ARCHIVED.value: frozenset(),
}


@dataclass(frozen=True, slots=True)
class AutomationSpec:
    automation_type: AutomationType
    allowed_triggers: frozenset[str]
    event_name: str | None
    condition_ranges: dict[str, tuple[int, int, int]]  # key -> (min, max, default)
    description: str


AUTOMATION_SPECS: dict[str, AutomationSpec] = {
    AutomationType.ATTENDANCE_SUMMARY_NOTICE.value: AutomationSpec(
        automation_type=AutomationType.ATTENDANCE_SUMMARY_NOTICE,
        allowed_triggers=frozenset({AutomationTriggerType.SCHEDULED.value}),
        event_name=None,
        condition_ranges={"lookback_days": (1, 30, 1)},
        description="Notify authorized school staff with an aggregate attendance summary.",
    ),
    AutomationType.ATTENDANCE_EXCEPTION_ALERT.value: AutomationSpec(
        automation_type=AutomationType.ATTENDANCE_EXCEPTION_ALERT,
        allowed_triggers=frozenset({AutomationTriggerType.EVENT.value}),
        event_name="ATTENDANCE_SUBMITTED",
        condition_ranges={"absent_count_gte": (0, 500, 1)},
        description="Notify authorized school staff when submitted attendance has at least the configured number of absent students.",
    ),
    AutomationType.PENDING_LEAVE_REMINDER.value: AutomationSpec(
        automation_type=AutomationType.PENDING_LEAVE_REMINDER,
        allowed_triggers=frozenset({AutomationTriggerType.SCHEDULED.value}),
        event_name=None,
        condition_ranges={"older_than_days": (1, 30, 2)},
        description="Remind authorized school staff about pending leave applications older than a threshold.",
    ),
    AutomationType.LOW_STOCK_ALERT.value: AutomationSpec(
        automation_type=AutomationType.LOW_STOCK_ALERT,
        allowed_triggers=frozenset({AutomationTriggerType.SCHEDULED.value}),
        event_name=None,
        condition_ranges={"min_low_stock_items": (0, 1000, 1)},
        description="Notify authorized school staff when low-stock inventory items reach a threshold.",
    ),
}


def can_transition(current_status: str, target_status: str) -> bool:
    return target_status in LIFECYCLE_TRANSITIONS.get(current_status, frozenset())


def assert_transition(current_status: str, target_status: str) -> None:
    if not can_transition(current_status, target_status):
        raise ConflictError(
            f"Automation cannot move from {current_status} to {target_status}.",
            code="INVALID_AUTOMATION_TRANSITION",
            details={"current_status": current_status, "target_status": target_status},
        )


def get_spec(automation_type: str) -> AutomationSpec:
    spec = AUTOMATION_SPECS.get(automation_type)
    if spec is None:
        raise InvalidRequestError(
            f"Unsupported automation type: {automation_type}",
            code="AUTOMATION_TYPE_INVALID",
            details={"supported_types": sorted(AUTOMATION_SPECS)},
        )
    return spec


def validate_conditions(automation_type: str, conditions: dict | None) -> dict[str, int]:
    spec = get_spec(automation_type)
    if conditions is None:
        conditions = {}
    if not isinstance(conditions, dict):
        raise InvalidRequestError(
            "Automation conditions must be an object.", code="AUTOMATION_INVALID_CONDITIONS"
        )
    unknown = set(conditions) - set(spec.condition_ranges)
    if unknown:
        raise InvalidRequestError(
            "Unsupported automation condition fields.",
            code="AUTOMATION_INVALID_CONDITIONS",
            details={"unknown_fields": sorted(unknown), "allowed_fields": sorted(spec.condition_ranges)},
        )
    normalized: dict[str, int] = {}
    for key, (minimum, maximum, default) in spec.condition_ranges.items():
        value = conditions.get(key, default)
        if type(value) is not int:
            raise InvalidRequestError(
                f"Condition {key} must be an integer.",
                code="AUTOMATION_INVALID_CONDITIONS",
                details={"field": key},
            )
        if value < minimum or value > maximum:
            raise InvalidRequestError(
                f"Condition {key} must be between {minimum} and {maximum}.",
                code="AUTOMATION_INVALID_CONDITIONS",
                details={"field": key, "min": minimum, "max": maximum},
            )
        normalized[key] = value
    return normalized


def validate_action_config(action_config: dict | None) -> dict[str, list[str]]:
    if action_config is None:
        action_config = {}
    if not isinstance(action_config, dict):
        raise InvalidRequestError(
            "Automation action configuration must be an object.",
            code="AUTOMATION_INVALID_ACTION_CONFIG",
        )
    unknown = set(action_config) - {"recipient_roles"}
    if unknown:
        raise InvalidRequestError(
            "Unsupported automation action configuration fields.",
            code="AUTOMATION_INVALID_ACTION_CONFIG",
            details={"unknown_fields": sorted(unknown)},
        )
    roles = action_config.get("recipient_roles", DEFAULT_RECIPIENT_ROLES)
    if not isinstance(roles, list) or not roles or len(roles) > 5:
        raise InvalidRequestError(
            "recipient_roles must be a non-empty list of up to 5 role codes.",
            code="AUTOMATION_INVALID_ACTION_CONFIG",
        )
    if any(not isinstance(role, str) or role not in ALLOWED_RECIPIENT_ROLES for role in roles):
        raise InvalidRequestError(
            "recipient_roles contains an unsupported role code.",
            code="AUTOMATION_INVALID_ACTION_CONFIG",
            details={"allowed_roles": list(ALLOWED_RECIPIENT_ROLES)},
        )
    unique_roles = list(dict.fromkeys(roles))
    return {"recipient_roles": unique_roles}


def validate_trigger_and_schedule(
    automation_type: str,
    *,
    trigger_type: str,
    schedule_frequency: str | None = None,
    schedule_time: str | None = None,
    schedule_day_of_week: int | None = None,
    schedule_day_of_month: int | None = None,
    event_name: str | None = None,
) -> dict:
    spec = get_spec(automation_type)
    if trigger_type not in {t.value for t in AutomationTriggerType}:
        raise InvalidRequestError(
            "Unsupported trigger type.", code="AUTOMATION_TRIGGER_INVALID"
        )
    if trigger_type not in spec.allowed_triggers:
        raise InvalidRequestError(
            f"{automation_type} does not support the {trigger_type} trigger.",
            code="AUTOMATION_TRIGGER_NOT_ALLOWED",
            details={"allowed_triggers": sorted(spec.allowed_triggers)},
        )

    if trigger_type == AutomationTriggerType.EVENT.value:
        expected_event = spec.event_name
        if expected_event is None or event_name != expected_event:
            raise InvalidRequestError(
                "The event trigger does not match this automation type.",
                code="AUTOMATION_EVENT_INVALID",
                details={"allowed_event": expected_event},
            )
        return {
            "trigger_type": trigger_type,
            "event_name": event_name,
            "schedule_frequency": None,
            "schedule_time": None,
            "schedule_day_of_week": None,
            "schedule_day_of_month": None,
        }

    if event_name is not None:
        raise InvalidRequestError(
            "Scheduled automations cannot define an event name.",
            code="AUTOMATION_EVENT_NOT_ALLOWED",
        )
    if schedule_frequency not in {f.value for f in ScheduleFrequency}:
        raise InvalidRequestError(
            "Scheduled automations require a valid frequency.",
            code="AUTOMATION_SCHEDULE_INVALID",
            details={"allowed_frequencies": [f.value for f in ScheduleFrequency]},
        )
    if not schedule_time or not is_valid_time(schedule_time):
        raise InvalidRequestError(
            "Scheduled automations require schedule_time in HH:MM format.",
            code="AUTOMATION_SCHEDULE_INVALID",
        )
    if schedule_frequency == ScheduleFrequency.WEEKLY.value:
        if type(schedule_day_of_week) is not int or not (0 <= schedule_day_of_week <= 6):
            raise InvalidRequestError(
                "Weekly automations require schedule_day_of_week from 0 (Monday) to 6 (Sunday).",
                code="AUTOMATION_SCHEDULE_INVALID",
            )
        schedule_day_of_month = None
    elif schedule_frequency == ScheduleFrequency.MONTHLY.value:
        if type(schedule_day_of_month) is not int or not (1 <= schedule_day_of_month <= 28):
            raise InvalidRequestError(
                "Monthly automations require schedule_day_of_month from 1 to 28.",
                code="AUTOMATION_SCHEDULE_INVALID",
            )
        schedule_day_of_week = None
    else:
        schedule_day_of_week = None
        schedule_day_of_month = None

    return {
        "trigger_type": trigger_type,
        "event_name": None,
        "schedule_frequency": schedule_frequency,
        "schedule_time": schedule_time,
        "schedule_day_of_week": schedule_day_of_week,
        "schedule_day_of_month": schedule_day_of_month,
    }


def next_run_for_automation(
    *,
    frequency: str,
    run_time: str,
    day_of_week: int | None,
    day_of_month: int | None,
    tz_name: str | None,
    now_utc: datetime | None = None,
) -> datetime:
    return compute_next_run_at(
        now_utc=now_utc or datetime.now(UTC),
        frequency=frequency,
        run_time=run_time,
        day_of_week=day_of_week,
        day_of_month=day_of_month,
        tz_name=tz_name,
    )
