# Phase 5 — Communication (Announcements, Notifications, Delivery)

## Scope and ownership

| Concept | Table(s) | Notes |
|---|---|---|
| Announcements | `announcements`, `announcement_targets`, `announcement_recipients` | School-scoped; lifecycle `DRAFT → SCHEDULED | PUBLISHED → EXPIRED | ARCHIVED`; soft delete for drafts/scheduled only |
| Notifications | `notifications` | Per-user in-app notifications, deduplicated by `dedupe_key` |
| Preferences | `notification_preferences` | Org-wide per user/type/channel; defaults: INAPP on, EMAIL/SMS off |
| External delivery | `notification_deliveries`, `notification_delivery_attempts` | Outbox-style queue with retry/backoff/dead-letter and attempt history |
| Attachments | `documents` rows (`entity_type = ANNOUNCEMENT`, `document_type = ATTACHMENT`) | Metadata in PostgreSQL, files in private object storage via existing documents module |

All new tables carry `school_id` and `organization_id` (preferences are
user+organization) and RLS policies bound to `app_user`. `app/db/rls.py` lists
every tenant table in the coverage check. Migration `0035_communication.py`
creates the schema, indexes, constraints, RLS policies, audit actions and the
`claim_notification_deliveries` SECURITY DEFINER function.

## Announcements lifecycle

* **Create** (`DRAFT` or scheduled via `publish_mode = SCHEDULED`). With
  `publish_mode = SCHEDULED`, `scheduled_at` (preferred) or legacy
  `published_at` must be in the future; the announcement is stored as
  `SCHEDULED` and an `ANNOUNCEMENT_SCHEDULED` outbox event is queued.
* **Edit** only while `DRAFT` or `SCHEDULED`; `PUBLISHED`/`EXPIRED`/`ARCHIVED`
  are read-only. Updates use optimistic concurrency (`version`) and return
  `409 STALE_RESOURCE` on mismatch.
* **Schedule** (`POST /announcements/{id}/schedule`): only draft/scheduled; time
  must be future and before `expires_at`.
* **Publish** (`POST /announcements/{id}/publish`): only draft/scheduled. With a
  future `published_at`, delegates to schedule. At publish time the server:
  1. Resolves recipients from validated targets (effective-dated active
     enrolments, active guardians, active school memberships; deduplicated).
  2. Snapshots them into `announcement_recipients`.
  3. Sets `PUBLISHED`, `published_at`, snapshots fields on the announcement.
  4. Queues an `ANNOUNCEMENT_PUBLISHED` outbox event and (if `expires_at`) an
     `ANNOUNCEMENT_EXPIRY` event.
* **Expire**: expiry event publishes only while `PUBLISHED`; sets `EXPIRED`.
  Expired announcements are hidden from non-manager visibility and the feed.
* **Archive**: allowed for any non-archived status; hidden from feed/non-manager
  views. Sets `archived_at`.
* **Delete**: only `DRAFT`/`SCHEDULED`; soft deletes (`deleted_at`).

### Audience targeting

`target_type` values: `SCHOOL`, `CLASS`, `COHORT`, `ROLE`, `STUDENT`.

* Server validates each target belongs to the active school/organization.
  Cross-school IDs, platform roles, missing IDs, `SCHOOL` with an ID and
  duplicate `(type, id)` pairs are rejected (`ANNOUNCEMENT_INVALID_TARGET`,
  `ANNOUNCEMENT_TARGET_NOT_FOUND`, `ANNOUNCEMENT_DUPLICATE_TARGET`).
* `CLASS`/`COHORT` resolve students with active enrolments effective on the
  publication date (and their active guardians). `STUDENT` targets one student
  and their active guardians. `ROLE` resolves active school memberships holding
  the role code. `SCHOOL` resolves every active member of the school.
* `POST /announcements/audience/preview` returns `total_recipients`,
  per-target counts, role breakdown and a sample of recipients (names only).

### Visibility and authorization

* Managers (any of create/update/publish/schedule/archive/delete) see all
  non-deleted announcements in their school.
* Other users see only `PUBLISHED`, non-expired announcements where they are in
  the recipient snapshot, or legacy untargeted/`SCHOOL` announcements.
  Everything else returns `404 ANNOUNCEMENT_NOT_FOUND` to avoid leaking drafts.
* Platform admins have read-only oversight through
  `GET /platform/communication/overview` and
  `GET /platform/communication/schools/{school_id}/summary` (requires
  `platform.communication.read` and `X-School-ID` for school drill-down). These
  routes never return bodies, recipient identities or credentials, and cannot
  create, publish or edit announcements.
* FastAPI routes require permissions; repositories filter by `ctx.school_id` and
  `ctx.organization_id`; PostgreSQL RLS enforces tenant isolation and fails
  closed when tenant context is missing.

## API summary (prefix `/api/v1`)

| Method & path | Permission |
|---|---|
| `GET /announcements`, `GET /announcements/feed`, `GET /announcements/{id}` | `announcements.announcement.list` / `.read` |
| `POST /announcements`, `PATCH /announcements/{id}` | `.create` / `.update` |
| `POST /announcements/{id}/publish` | `.publish` |
| `POST /announcements/{id}/schedule` | `.schedule` |
| `POST /announcements/{id}/archive`, `DELETE /announcements/{id}` | `.archive` / `.delete` |
| `POST /announcements/audience/preview` | `.manage_audience` |
| `GET /announcements/{id}/attachments` | `.read` |
| `POST /announcements/{id}/attachments/upload-url`, `POST .../{doc}/confirm`, `DELETE .../{doc}` | `.update` |
| `GET /announcements/{id}/attachments/{doc}/download-url` | `.read` (+ visibility check) |
| `GET /notifications`, `GET /notifications/unread-count` | `notifications.notification.list` |
| `POST /notifications/{id}/read`, `POST /notifications/read-all` | `.update` |
| `GET|PUT /notifications/preferences` | `.preference` |
| `GET /platform/communication/overview`, `GET /platform/communication/schools/{id}/summary` | `platform.communication.read` |

Role catalog grants (`scripts/sync_roles.py`): PRINCIPAL, TEACHER, STAFF,
PARENT and STUDENT receive announcement list/read, notification
list/update/preference and document list/read. Management roles keep
create/update/publish/schedule/archive/delete/manage_audience.

## Notifications and delivery

### In-app notifications

`announcements.published` outbox handler fans out to snapshotted recipients.
Each user gets one notification per `(user, type, dedupe_key)` where
`dedupe_key` includes the announcement ID; re-deliveries are no-ops.
`notifications` respects in-app preference (default on).

### External channels (EMAIL, SMS)

* Preferences are opt-in per user/type/channel. If disabled or the channel is
  not configured, no delivery row is queued.
* At notification creation, an enabled+configured external channel creates a
  `notification_deliveries` row (`PENDING`) inside the DB transaction. No
  provider HTTP call happens inside the transaction.
* A separate process, `app.workers.delivery_worker`, claims batches via
  `claim_notification_deliveries` (SECURITY DEFINER, locks rows with
  `FOR UPDATE SKIP LOCKED` across tenants), then sends HTTP calls outside the
  transaction and records outcomes in a new transaction.
* Retry: failed attempts set `RETRYING`, store `next_attempt_at` with exponential
  backoff (`base * 2^(attempts-1)`, capped at 1 hour). On reaching
  `delivery_max_attempts` the row becomes `DEAD_LETTERED`. Attempt history is
  stored in `notification_delivery_attempts` (status, HTTP status, error,
  duration).
* Unconfigured channel rows (for example queued when credentials were later
  removed) are marked `SKIPPED` without an HTTP call.
* Providers are provider-neutral HTTP adapters in `app/workers/providers.py`.
  Configure via env: `EMAIL_PROVIDER_URL`, `EMAIL_PROVIDER_API_KEY`,
  `EMAIL_FROM_ADDRESS`, `SMS_PROVIDER_URL`, `SMS_PROVIDER_API_KEY`,
  `SMS_SENDER_ID`, timeouts, plus `DELIVERY_POLL_INTERVAL_SECONDS`,
  `DELIVERY_BATCH_SIZE`, `DELIVERY_MAX_ATTEMPTS`,
  `DELIVERY_BACKOFF_BASE_SECONDS`, `DELIVERY_LOCK_TIMEOUT_SECONDS`.
  When URL/key are empty the channel is not configured. Adapters can be mocked
  in tests; real provider contracts are not verified without credentials.

### Scheduled/expiring announcements

Outbox handlers use `next_attempt_at` for a future schedule:
`ANNOUNCEMENT_SCHEDULED` publishes at `scheduled_at` (stale events for an old
schedule are no-ops); `ANNOUNCEMENT_EXPIRY` expires at `expires_at`.

## Attachments

Attachments reuse `app/modules/documents`. Upload is only allowed while the
announcement is `DRAFT`/`SCHEDULED` and requires `announcements.announcement.update`.
Downloads require `announcements.announcement.read` plus announcement visibility
and produce short-lived signed URLs via object storage. Deleting an attachment
soft-deletes the document.

## Workers and operations

Run API, outbox dispatcher and delivery worker as separate processes:

```bash
cd school-os-api
make migrate
make dev
make worker            # outbox dispatcher (announcement schedule/expiry + fan-out)
make delivery-worker   # external delivery worker
```

One-shot variants: `make worker-once`, `make delivery-worker-once`.
Multi-worker safety: outbox rows are claimed with `FOR UPDATE SKIP LOCKED`;
deliveries use `claim_notification_deliveries` with lease timeout.

## Testing and verification

| Suite | Command | Requires |
|---|---|---|
| Unit | `.venv/Scripts/python -m pytest tests/unit -q` | none |
| Communication integration | `.venv/Scripts/python -m pytest tests/integration/test_communication.py -q` | PostgreSQL test DB + migrations |
| Security | `.venv/Scripts/python -m pytest tests/security/test_communication_security.py -q` | PostgreSQL test DB + migrations |
| Concurrency | `.venv/Scripts/python -m pytest tests/concurrency/test_communication_concurrency.py -q` | PostgreSQL test DB + migrations |
| RLS coverage | `.venv/Scripts/python -m pytest tests/integration/test_rls_coverage.py -q` | PostgreSQL |
| Worker tenant context | `.venv/Scripts/python -m pytest tests/integration/test_worker_tenant_context.py -q` | PostgreSQL |
| Lint | `.venv/Scripts/python -m ruff check app tests scripts` | none |

External provider calls are tested with mocked HTTP transports; real email/SMS
delivery and real S3 uploads are not verified in local test runs.

## Troubleshooting

* **Scheduled announcement did not publish** — check the outbox dispatcher is
  running (`make worker`), and that the outbox row is not `FAILED` with a
  `next_attempt_at` in the future. The scheduled event is a no-op if the
  announcement was rescheduled or manually published.
* **No email/SMS queued** — confirm the user enabled the channel in
  `/notifications/preferences` and `*_PROVIDER_URL` + `*_PROVIDER_API_KEY` are
  set. Unconfigured channels are skipped.
* **Deliveries stuck in `PROCESSING`** — a crashed worker leaves the lease until
  `DELIVERY_LOCK_TIMEOUT_SECONDS`; the claim function reclaims expired leases.
* **Attachment upload returns not editable** — published/expired/archived
  announcements cannot receive new attachments.
* **Platform summary returns 404** — the school drill-down requires
  `X-School-ID` matching the target school and a platform admin token with
  `platform.communication.read`.
