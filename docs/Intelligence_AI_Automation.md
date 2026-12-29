# Intelligence, AI and Automation (Phase 8)

Phase 8 adds three bounded capabilities under `/api/v1`:

- **Intelligence reporting** (`/intelligence`): code-defined aggregate reports, deterministic
  insights and CSV export through the existing export-job pipeline.
- **AI assistance** (`/ai`): optional provider-neutral summary text and a restricted assistant
  that routes predefined questions to approved reports. No tools, SQL or mutations.
- **Automation** (`/automations`): school-scoped bounded automations with lifecycle,
  explicit triggers/conditions, fixed in-app notification actions and execution history.

Platform oversight is aggregate-only at `/platform/intelligence/overview`.

## Tenant isolation and safety boundaries

- Every tenant endpoint requires school context and rejects platform-admin impersonation of a
  school (`require_school`). All queries filter by `school_id`.
- `automations` and `automation_runs` are school-scoped tables with fail-closed RLS policies in
  migration `0038_phase8_intelligence`.
- The platform overview reads only counts from platform metadata (`outbox_events`,
  `background_jobs`) and append-only audit metadata. It exposes no student, employee, prompt,
  conversation, document or automation content.
- AI never computes metrics. Deterministic report code computes all numbers first. Model output
  is only accepted after numeric validation against the source context. If validation fails or no
  provider is configured, deterministic text is used.
- The assistant maps keywords to fixed report keys. Questions with prompt-injection, SQL or
  cross-school phrases are rejected before report execution.
- Automation actions only create in-app `AUTOMATION` notifications for active same-school users
  with allowed role codes (`SCHOOL_ADMIN`, `PRINCIPAL`, `ORG_ADMIN`). There are no arbitrary URLs,
  code execution, SQL, record mutations or cross-school targets.

## Approved reports and metric definitions

The source of truth for report keys, descriptions, data sources, notes and metric formulas is
`app/modules/intelligence/definitions.py`. The API also serves it at
`GET /api/v1/intelligence/definitions`.

Report keys: `school_overview`, `attendance_summary`, `attendance_trend`,
`enrollment_summary`, `hr_summary`, `communication_summary`, `operations_summary`,
`data_quality_summary`.

Key rules:

- Filters: `start_date`, `end_date`, `academic_year_id`, `cohort_id`, `academic_class_id`.
  Section and class ids must exist in the same school, and a section must belong to the
  selected class and academic year when those filters are combined.
- Date boundaries are school-local using the school's configured timezone.
- Ranges are limited to 366 days; ranges inside a selected academic year must stay in that year.
- Attendance metrics count only `SUBMITTED` and `AMENDED` sessions. `PRESENT` rate is
  `present / (present + absent + late + excused) * 100`. Holidays are excluded.
- Staff present rate excludes `ON_LEAVE`.
- Enrollment counts deduplicate `student_id` where distinct students are reported.
- `active_students` is a school-wide current snapshot; it is not narrowed by academic-year,
  section or class filters. Other enrollment metrics respect those filters.
- Low stock and overdue library loans are evaluated as of the report end date.
- Percentages with a zero denominator return `0.0`, rounded to two decimals.
- Reports contain aggregate counts/percentages and bounded trend/breakdown rows; they never expose
  student or employee personal data.

Deterministic insights use fixed rules in `app/modules/intelligence/insights.py` (for example,
attendance present rate below 85%, pending leave backlog, overdue loans, low stock, active
students without active enrollment, students without contact details, draft attendance sessions).
They are not AI predictions.

Exports use `report_type = INTELLIGENCE_REPORT` in `export_jobs`, with validated filters embedded
in the job. CSV output is generated from the deterministic report result. Generation requires both
`intelligence.report.read` and `intelligence.report.export`; downloading the completed job uses the
existing reports download endpoint, which also requires `reports.export.read`.

## AI configuration and data handling

Environment variables (see `.env.example`):

```
AI_PROVIDER_NAME=http_compatible
AI_PROVIDER_URL=
AI_PROVIDER_API_KEY=
AI_PROVIDER_MODEL=school-os-summary
AI_PROVIDER_TIMEOUT_SECONDS=15
AI_MAX_RETRIES=1
AI_MAX_OUTPUT_TOKENS=512
AI_MAX_RESPONSE_CHARS=4000
AI_DAILY_REQUEST_LIMIT_PER_SCHOOL=200
```

When `AI_PROVIDER_URL` or `AI_PROVIDER_API_KEY` is empty, the provider is disabled and
`NullProvider` is used. Summaries and assistant answers use deterministic templates. When a
provider is configured, a generic HTTP adapter sends only a minimal aggregate context
(report key, title, period, timezone, metrics, record counts). System instructions and user/task
prompts are separate messages. Provider responses are plain text only.

Data handling and retention:

- Prompts, report source context and model responses are not persisted in the database. Audit log
  entries record action metadata (report key, source, fallback reason, question length) and never
  store the raw question or model output. Each request writes one AI audit action.
- Only aggregate report numbers are sent to the provider; no student/staff/parent personal data.
- Output is length-bounded, control characters are removed, and every number must exist in the
  deterministic context. Output containing URLs, HTML/script, code fences, SQL statements or
  prompt-injection phrases is rejected and replaced with deterministic text.
- Summary provider failures fall back to deterministic text and emit `AI_PROVIDER_FALLBACK`.
  Assistant requests always emit `AI_ASSISTANT_QUERIED` with the fallback reason in metadata.
- Daily per-school AI request limits are checked before report or provider work and apply to
  supported and unsupported assistant questions. Limits are counted from audit rows for the
  current school.

Endpoints:

- `GET /api/v1/ai/status`
- `POST /api/v1/ai/summaries/report`
- `POST /api/v1/ai/assistant/query`

The status endpoint reports provider configuration, limits, handling notes and retention notes.
No provider-specific SDK is required or added.

## Automation model and lifecycle

Automation types:

- `ATTENDANCE_SUMMARY_NOTICE` — scheduled; condition `lookback_days` (1..30, default 1).
- `ATTENDANCE_EXCEPTION_ALERT` — event `ATTENDANCE_SUBMITTED`; condition `absent_count_gte`
  (0..500, default 1).
- `PENDING_LEAVE_REMINDER` — scheduled; condition `older_than_days` (1..30, default 2).
- `LOW_STOCK_ALERT` — scheduled; condition `min_low_stock_items` (0..1000, default 1).

Trigger rules: scheduled automations require `schedule_frequency` (`DAILY`, `WEEKLY`,
`MONTHLY`), `schedule_time` in strict two-digit `HH:MM` form and, for `WEEKLY`,
`schedule_day_of_week` 0..6 (Monday=0), or for `MONTHLY`, `schedule_day_of_month` 1..28. Event
automations require the matching allowlisted `event_name`. Unknown condition or action fields are
rejected.

Action configuration: `recipient_roles` is a non-empty deduplicated list (max 5) from
`SCHOOL_ADMIN`, `PRINCIPAL`, `ORG_ADMIN`. Default is `SCHOOL_ADMIN`.

Lifecycle:

```
DRAFT -> ACTIVE -> PAUSED -> ACTIVE
DRAFT -> ARCHIVED
ACTIVE -> ARCHIVED
PAUSED -> ARCHIVED
```

Editing is allowed only in `DRAFT` or `PAUSED`. Lifecycle and edit requests require the current
`version`; stale versions return `STALE_RESOURCE`. Archive is terminal and preserves all runs
(`ON DELETE RESTRICT`).

Execution:

- Activation of a scheduled automation computes the next school-local occurrence and publishes an
  `AUTOMATION_SCHEDULED` outbox event with `next_attempt_at = next_run_at`.
- The outbox dispatcher handles `AUTOMATION_SCHEDULED` via the existing retry/dead-letter
  infrastructure. The handler verifies status/trigger and current `next_run_at`, schedules the
  next occurrence after a successful run, and records the run in `automation_runs`.
- `ATTENDANCE_SUBMITTED` processing still sends parent notifications, then evaluates active
  event automations for the same school and event.
- Idempotency: unique `(automation_id, occurrence_key)` on `automation_runs`. Scheduled keys are
  the scheduled UTC instant; event keys are the source outbox `event_id`. Completed occurrences
  are not executed again on worker retries. Failed runs are retried with incremented attempts.
- Notifications use dedupe keys per automation/occurrence/user and audit actions use the existing
  `audit_logs` stream (`AUTOMATION_EXECUTED`, `AUTOMATION_EXECUTION_FAILED`, and lifecycle actions).
- `next_run_at` is cleared on pause/archive. Stale scheduled outbox events after rescheduling are
  ignored.
- If an occurrence still fails on the outbox dispatcher's final attempt, the handler advances
  `next_run_at` and publishes the next occurrence before the event is dead-lettered, so one failed
  occurrence does not stop an ACTIVE automation. The failed run stays in history with its error.
- Dead-lettered outbox rows are `FAILED` with `next_attempt_at = NULL` and are not claimed again.
  Unknown event names and permanent handler failures also reach this terminal state after the
  configured attempt limit.
- Run history is paginated at `GET /api/v1/automations/{id}/runs`.

## Permissions

Registered codes:

- Intelligence: `intelligence.dashboard.read`, `intelligence.report.read`,
  `intelligence.report.export`, `intelligence.insight.list`.
- AI: `ai.assistant.query`, `ai.summary.create`.
- Automation: `automation.automation.list/read/create/update/activate/pause/archive`,
  `automation.automation_run.list`.
- Platform only: `platform.intelligence.read`.

`scripts/sync_roles.py` grants school/org admins all tenant permissions via existing module
rules. Principals get read-only intelligence, assistant/summary and automation read/list
permissions. Teachers, staff, parents and students get none by default. The platform admin role
gets `platform.intelligence.read` through the platform-only permission sync path. Run
`make sync-perms && make sync-roles` after migration.

## Migration

`0038_phase8_intelligence.py` (down revision `0037_school_operations`):

- creates `automations` and `automation_runs` with check constraints, indexes and FKs;
- adds fail-closed school-scoped RLS policies for both tables;
- expands `ck_audit_logs_action` with the 10 Phase 8 audit actions;
- expands `ck_export_jobs_report_type` with `INTELLIGENCE_REPORT`;
- expands notification type checks (`ck_notifications_type`,
  `ck_notification_preferences_type`, `ck_notification_deliveries_type`) with `AUTOMATION`;
- downgrade drops policies/indexes/tables and intentionally keeps expanded value constraints so
  existing audit/export/notification rows remain valid.

Run with `make migrate`. Rollout note: deploy migration + `sync_permissions.py` + `sync_roles.py`
before enabling new routes/UI.

## UI

Portal routes: `/intelligence` (overview and insights), `/intelligence/reports` (catalogue, filters,
run, summary, CSV export), `/intelligence/assistant` (restricted question form, sources,
configuration/data handling), `/automation` (list, status filter, create draft) and
`/automation/[automationId]` (lifecycle actions, edit in draft/paused, run history). Nav items are
permission-gated.

Admin route: `/platform/intelligence` — aggregate AI provider/usage, automation audit counts,
outbox/jobs counts and configuration presence. No per-school content.

## Tests

- Unit (no DB): `tests/unit/test_intelligence_domain.py`,
  `tests/unit/test_ai_guardrails.py`, `tests/unit/test_automation_domain.py`,
  `tests/unit/test_audit_action_enum.py`.
- Integration (requires PostgreSQL): `tests/integration/test_intelligence_ai_automation.py`
  covers report execution and validation, deterministic AI fallback, CSV export,
  permissions/tenant isolation, automation lifecycle, scheduled execution, stale-event no-op and
  archive terminal state. `test_outbox_worker_reliability.py` covers terminal dead-lettering and
  missing worker tenant context. `test_phase8_security_and_concurrency.py` covers RLS
  cross-school writes, export authorization, event-trigger idempotency, notification fan-out and
  concurrent duplicate execution.
- Portal: `__tests__/intelligence-automation.test.tsx` and real-stack `e2e/phase8.spec.ts`
  (intelligence, report download, assistant, automation lifecycle, mobile viewport).
- Admin: `__tests__/platform-intelligence.test.tsx` and real-stack `e2e/phase8-admin.spec.ts`.
- Existing integration suites cover RLS coverage, fail-closed RLS, tenant isolation and worker
  tenant context. Full multi-process stress, live-provider tests and exhaustive visual review
  remain deferred; see the implementation report.

## Deferred

- Real provider integration tests and prompt/token cost tracking.
- Scheduled forecast/trend prediction (deterministic trends only are implemented).
- Email/SMS delivery for automation actions (in-app only).
- Natural-language assistant beyond the fixed topic catalogue.
- Per-school insight configuration thresholds.
- Automation execution for additional future domain events beyond `ATTENDANCE_SUBMITTED`.
