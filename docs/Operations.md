# School Operations

Phase 7 adds four operational domains under `/api/v1/operations`: transport, library, inventory/assets, and hostel. Each domain is school-scoped, uses the existing person/student/employee models, and enforces tenant isolation through API, service, repository, and RLS.

## Scope implemented

- Transport: routes, stops, vehicles, effective-dated route assignments, effective-dated student transport assignments, capacity checks, history.
- Library: borrowing policies, books, physical copies, loans, renewals, returns, reservations.
- Inventory and assets: categories, locations, items, stock movement ledger, balances, assets, assignments, events.
- Hostel: hostels, rooms, beds, effective-dated student allocations, transfers, release.
- Platform admin: read-only aggregated operational summary at `/platform/operations/schools/{school_id}/summary`.

## Deferred

- Procurement, purchase orders, vendor payments, accounting.
- Library fines and payments.
- Live GPS tracking.
- Hostel visitors, incidents, maintenance requests beyond asset events.
- Payroll and performance (Phase 6 deferred).

## Permissions

Permission codes are registered in `app/modules/operations/permissions.py` and `app/modules/platform_/operations/permissions.py`. School administrators receive all tenant operations permissions. Principals receive read access. Teachers and staff receive read-only library catalogue access. Operational mutations require the matching domain permission.

## Migration

Migration `0037_school_operations.py` creates all operational tables, constraints, indexes, audit integration, and RLS policies. Head is `0037_school_operations`.

## Tests

- Integration: `tests/integration/test_operations.py`
- Helpers: `tests/operations_helpers.py`
- RLS coverage: `tests/integration/test_rls_coverage.py`
- Unit baseline: `tests/unit` (87 passed)

## Notes

- Run `scripts/sync_roles.py` in existing environments to apply updated role grants.
- Real provider delivery and browser E2E remain unverified.
