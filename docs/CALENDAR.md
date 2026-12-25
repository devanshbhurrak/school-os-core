# Phase 4 — School Calendar, Working Days and Holiday Management

## Ownership and scope

| Concept | Table | Scope |
|---|---|---|
| School calendar | `school_calendars` | One active calendar per `(school_id, academic_year_id)` |
| Weekly working-day pattern | `working_day_rules` | Effective-dated rows per weekday (0=Mon … 6=Sun) |
| Exceptions (holiday / special working day / half day) | `calendar_exceptions` | At most one active exception per calendar per date |
| School events | `school_events` | Informational only; never change day classification |
| Calendar writes / attendance | `attendance_sessions.is_exceptional`, `exceptional_reason` | Authorized non-working-day attendance |

All four calendar tables carry `school_id` and `organization_id`, have RLS
`tenant_isolation` policies bound to `app_user`, and are listed in
`SCHOOL_SCOPED_TABLES`.

## Working-day resolution (single authoritative service)

`app/modules/calendar/resolver.py` is the only code that decides a day type.
Precedence, highest first:

1. Explicit `calendar_exceptions` row for the date.
   * `PUBLIC_HOLIDAY` / `SCHOOL_HOLIDAY` → `NON_WORKING_DAY`
   * `SPECIAL_WORKING_DAY` → `SPECIAL_WORKING_DAY`
   * `HALF_DAY` → `HALF_DAY`
2. Newest `working_day_rules` row for the weekday with `effective_from <= date`.
3. Documented default when no calendar/rule exists: Mon–Fri working, Sat–Sun off.

`is_working_day` is true for `WORKING_DAY`, `HALF_DAY` and
`SPECIAL_WORKING_DAY`. Conflict resolution is deterministic because the partial
unique indexes reject conflicting writes:
* `uq_calendar_exceptions_calendar_date_active`
* `uq_working_day_rules_calendar_weekday_effective`
* `uq_school_calendars_school_year_active`

Range queries (`resolve_range`) use one query for exceptions, one for rules and
one for the academic year, then compute every day in memory — no per-day queries.

## Historical truth and retroactive corrections

* Weekly pattern changes insert/update rules keyed by `effective_from`; earlier
  dates keep their earlier rule.
* Calendar writes are audited in the same transaction (`CALENDAR_*` audit
  actions with before/after snapshots, actor, request ID, reason).
* Changing a date before today requires `calendar.calendar.retroactive` and a
  non-empty reason. This includes deleting a past exception.
* Calendar changes never modify attendance sessions/records.

## Attendance integration

`attendance.service.create_session`:
1. Takes the per-school advisory lock shared with calendar writes.
2. Locks the academic year (`FOR SHARE`) via existing Phase 3 guards.
3. Validates the session date is inside the academic year.
4. Calls `resolver.resolve_date` and rejects non-working days with
   `ATTENDANCE_DATE_NON_WORKING` unless `exceptional_reason` is supplied and the
   caller has `attendance.session.exceptional`.
5. Records `is_exceptional` / `exceptional_reason` and writes
   `ATTENDANCE_EXCEPTIONAL_SESSION_CREATED` for those sessions.
6. Half days and special working days are normal eligible attendance days.

## API (prefix `/api/v1`)

| Method & path | Permission |
|---|---|
| `GET /calendars`, `GET /calendars/{id}` | `calendar.calendar.list` / `.read` |
| `POST /calendars`, `PATCH /calendars/{id}`, `POST /calendars/{id}/archive` | `.create` / `.update` / `.archive` |
| `GET /calendars/{id}/summary` | `calendar.calendar.read` |
| `GET|PUT /calendars/{id}/weekly-pattern` | `calendar.working_day.read` / `.update` |
| `GET|POST /calendars/{id}/exceptions` | `calendar.exception.list` / `.create` |
| `POST /calendars/{id}/exceptions/bulk/preview` and `/bulk` | `calendar.exception.bulk_create` |
| `GET|PATCH|DELETE /calendar-exceptions/{id}` | `.read` / `.update` / `.delete` |
| `GET|POST /calendars/{id}/events`, `GET|PATCH|DELETE /calendar-events/{id}` | `calendar.event.*` |
| `GET /calendar-days?academic_year_id&from_date&to_date`, `GET /calendar-days/resolve?...` | `calendar.calendar.read` |

Bulk apply is atomic: any invalid/conflicting row returns
`CALENDAR_BULK_INVALID` with row results and writes nothing. Identical existing
entries are skipped so retries are safe.

## Error codes

`CALENDAR_NOT_FOUND`, `CALENDAR_ALREADY_EXISTS`, `CALENDAR_ARCHIVED`,
`CALENDAR_DATE_OUTSIDE_ACADEMIC_YEAR`, `CALENDAR_INVALID_DATE_RANGE`,
`CALENDAR_EXCEPTION_CONFLICT`, `CALENDAR_REASON_REQUIRED`,
`CALENDAR_RETROACTIVE_FORBIDDEN`, `CALENDAR_RETROACTIVE_REASON_REQUIRED`,
`CALENDAR_BULK_INVALID`, `CALENDAR_EXCEPTION_NOT_FOUND`,
`CALENDAR_EVENT_NOT_FOUND`, `ACADEMIC_YEAR_ARCHIVED`, `ACADEMIC_YEAR_CLOSING`,
`ATTENDANCE_DATE_NON_WORKING`, `ATTENDANCE_DATE_OUTSIDE_ACADEMIC_YEAR`,
`ATTENDANCE_EXCEPTIONAL_PERMISSION_REQUIRED`.

## Migration

`0034_school_calendar` (down_revision `0033_academic_year_integrity`).
Upgrade and downgrade were both verified on PostgreSQL. Migrations `0028` and
`0031` were tightened to skip tables that do not exist yet at those revisions
(only necessary because they iterate the live `SCHOOL_SCOPED_TABLES` list).
Migrations `0032` and `0033` were not modified.

## Product decisions / limitations

* Events are informational only. To make an event day a half day or holiday,
  create a calendar exception explicitly.
* The default weekly pattern (Mon–Fri) is seeded when a calendar is created and
  also used as fallback when no calendar exists.
