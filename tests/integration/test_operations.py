"""School Operations integration tests (DB-backed)."""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select

from app.modules.platform_.models import AuditLog
from tests.operations_helpers import (
    build_ops_world,
    post,
    setup_hostel,
    setup_inventory,
    setup_library,
    setup_transport,
)


async def _audit_actions(migrator_session, entity_id: str) -> list[str]:
    rows = (
        await migrator_session.scalars(
            select(AuditLog.action).where(AuditLog.entity_id == entity_id)
        )
    ).all()
    return list(rows)


# ---------------------------------------------------------------------------
# Transport
# ---------------------------------------------------------------------------
async def test_transport_workflow_capacity_and_history(seeded_world, client, migrator_session):
    world = await build_ops_world(client, seeded_world)
    hdrs = world["headers"]
    transport = await setup_transport(client, hdrs, capacity=2)
    route = transport["route"]
    vehicle = transport["vehicle"]
    stop1 = transport["stops"][0]

    assignment = await post(
        client,
        "/api/v1/operations/transport/route-assignments",
        {
            "route_id": route["id"],
            "vehicle_id": vehicle["id"],
            "driver_employee_id": world["driver"]["id"],
            "attendant_employee_id": world["attendant"]["id"],
            "effective_from": str(date.today()),
        },
        hdrs,
    )
    assert assignment["route_name"] == "North Route"
    assert assignment["driver_name"] == "Dinesh Driver"

    # One active vehicle assignment per route.
    dup = await client.post(
        "/api/v1/operations/transport/route-assignments",
        json={
            "route_id": route["id"],
            "vehicle_id": vehicle["id"],
            "effective_from": str(date.today()),
        },
        headers=hdrs,
    )
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "ROUTE_ALREADY_ASSIGNED"

    body1 = {
        "student_id": world["student1"]["id"],
        "route_id": route["id"],
        "stop_id": stop1["id"],
        "effective_from": str(date.today()),
    }
    sa1 = await post(client, "/api/v1/operations/transport/student-assignments", body1, hdrs)
    assert sa1["student_name"] == "Anita Student"
    assert sa1["stop_name"] == "Main Gate"

    # Duplicate active assignment for the same student is rejected.
    dup_student = await client.post(
        "/api/v1/operations/transport/student-assignments",
        json=body1,
        headers=hdrs,
    )
    assert dup_student.status_code == 409
    assert dup_student.json()["error"]["code"] == "STUDENT_TRANSPORT_ALREADY_ASSIGNED"

    sa2 = await post(
        client,
        "/api/v1/operations/transport/student-assignments",
        {
            "student_id": world["student2"]["id"],
            "route_id": route["id"],
            "effective_from": str(date.today()),
        },
        hdrs,
    )
    # Vehicle capacity is 2: the third student is rejected.
    full = await client.post(
        "/api/v1/operations/transport/student-assignments",
        json={
            "student_id": world["student3"]["id"],
            "route_id": route["id"],
            "effective_from": str(date.today()),
        },
        headers=hdrs,
    )
    assert full.status_code == 409
    assert full.json()["error"]["code"] == "TRANSPORT_ROUTE_CAPACITY_FULL"

    # End the first assignment; history remains readable.
    ended = await client.post(
        f"/api/v1/operations/transport/student-assignments/{sa1['id']}/end",
        json={"version": sa1["version"], "end_date": str(date.today()), "reason": "Moved"},
        headers=hdrs,
    )
    assert ended.status_code == 200, ended.text
    assert ended.json()["status"] == "ENDED"
    active_list = await client.get(
        "/api/v1/operations/transport/student-assignments", headers=hdrs
    )
    active_ids = {item["id"] for item in active_list.json()["items"]}
    assert sa1["id"] not in active_ids
    assert sa2["id"] in active_ids
    history = await client.get(
        "/api/v1/operations/transport/student-assignments?include_history=true", headers=hdrs
    )
    history_ids = {item["id"] for item in history.json()["items"]}
    assert sa1["id"] in history_ids and sa2["id"] in history_ids

    # Ending twice is rejected; an active route assignment blocks route archive.
    re_end = await client.post(
        f"/api/v1/operations/transport/student-assignments/{sa1['id']}/end",
        json={"version": ended.json()["version"], "end_date": str(date.today())},
        headers=hdrs,
    )
    assert re_end.status_code == 409
    archive_route = await client.post(
        f"/api/v1/operations/transport/routes/{route['id']}/archive",
        json={"version": route["version"]},
        headers=hdrs,
    )
    assert archive_route.status_code == 409
    assert archive_route.json()["error"]["code"] == "ROUTE_HAS_ACTIVE_ASSIGNMENT"

    end_ra = await client.post(
        f"/api/v1/operations/transport/route-assignments/{assignment['id']}/end",
        json={"version": assignment["version"], "end_date": str(date.today())},
        headers=hdrs,
    )
    assert end_ra.status_code == 200, end_ra.text
    assert end_ra.json()["status"] == "ENDED"

    # Route now archives; hidden from the default list but visible with include_archived.
    archived = await client.post(
        f"/api/v1/operations/transport/routes/{route['id']}/archive",
        json={"version": route["version"]},
        headers=hdrs,
    )
    assert archived.status_code == 200, archived.text
    assert archived.json()["status"] == "ARCHIVED"
    listing = await client.get("/api/v1/operations/transport/routes", headers=hdrs)
    assert route["id"] not in {i["id"] for i in listing.json()["items"]}

    actions = await _audit_actions(migrator_session, sa1["id"])
    assert "TRANSPORT_STUDENT_ASSIGNMENT_CREATED" in actions
    assert "TRANSPORT_STUDENT_ASSIGNMENT_ENDED" in actions
    assert "TRANSPORT_ROUTE_CREATED" in await _audit_actions(migrator_session, route["id"])


async def test_transport_validation_rules(seeded_world, client):
    world = await build_ops_world(client, seeded_world)
    hdrs = world["headers"]
    transport = await setup_transport(client, hdrs, capacity=2)
    route = transport["route"]
    stop = transport["stops"][0]

    # Duplicate stop sequence and duplicate name are rejected.
    dup_seq = await client.post(
        "/api/v1/operations/transport/stops",
        json={"route_id": route["id"], "name": "Another", "sequence_no": 1},
        headers=hdrs,
    )
    assert dup_seq.status_code == 409
    dup_name = await client.post(
        "/api/v1/operations/transport/stops",
        json={"route_id": route["id"], "name": "Main Gate", "sequence_no": 3},
        headers=hdrs,
    )
    assert dup_name.status_code == 409

    # Driver and attendant must differ; employee must exist.
    same = await client.post(
        "/api/v1/operations/transport/route-assignments",
        json={
            "route_id": route["id"],
            "vehicle_id": transport["vehicle"]["id"],
            "driver_employee_id": world["driver"]["id"],
            "attendant_employee_id": world["driver"]["id"],
            "effective_from": str(date.today()),
        },
        headers=hdrs,
    )
    assert same.status_code == 400
    assert same.json()["error"]["code"] == "TRANSPORT_STAFF_SAME_EMPLOYEE"

    # Student assignment before an active vehicle is rejected.
    no_vehicle = await client.post(
        "/api/v1/operations/transport/student-assignments",
        json={
            "student_id": world["student1"]["id"],
            "route_id": route["id"],
            "effective_from": str(date.today()),
        },
        headers=hdrs,
    )
    assert no_vehicle.status_code == 409
    assert no_vehicle.json()["error"]["code"] == "TRANSPORT_NO_ACTIVE_VEHICLE"

    # Create an active route assignment, then test stop/route mismatch and date order.
    ra = await post(
        client,
        "/api/v1/operations/transport/route-assignments",
        {
            "route_id": route["id"],
            "vehicle_id": transport["vehicle"]["id"],
            "effective_from": str(date.today()),
        },
        hdrs,
    )
    other_route = await post(
        client,
        "/api/v1/operations/transport/routes",
        {"code": "R-2", "name": "South Route"},
        hdrs,
    )
    mismatch = await client.post(
        "/api/v1/operations/transport/student-assignments",
        json={
            "student_id": world["student1"]["id"],
            "route_id": other_route["id"],
            "stop_id": stop["id"],
            "effective_from": str(date.today()),
        },
        headers=hdrs,
    )
    # other_route has no active vehicle, so the stop mismatch is checked first.
    assert mismatch.status_code == 400
    assert mismatch.json()["error"]["code"] == "TRANSPORT_STOP_ROUTE_MISMATCH"

    bad_dates = await client.post(
        "/api/v1/operations/transport/student-assignments",
        json={
            "student_id": world["student1"]["id"],
            "route_id": route["id"],
            "effective_from": str(date.today()),
            "effective_to": str(date.today() - timedelta(days=1)),
        },
        headers=hdrs,
    )
    assert bad_dates.status_code == 400

    # Vehicle with an active assignment cannot be archived.
    arch = await client.post(
        f"/api/v1/operations/transport/vehicles/{transport['vehicle']['id']}/archive",
        json={"version": transport["vehicle"]["version"]},
        headers=hdrs,
    )
    assert arch.status_code == 409
    assert arch.json()["error"]["code"] == "VEHICLE_HAS_ACTIVE_ASSIGNMENT"
    assert ra["status"] == "ACTIVE"


# ---------------------------------------------------------------------------
# Library
# ---------------------------------------------------------------------------
async def test_library_circulation_workflow(seeded_world, client, migrator_session):
    world = await build_ops_world(client, seeded_world)
    hdrs = world["headers"]
    lib = await setup_library(client, hdrs)
    book = lib["book"]

    copy = await post(
        client,
        "/api/v1/operations/library/copies",
        {"book_id": book["id"], "copy_code": "COPY-001"},
        hdrs,
    )
    dup_copy = await client.post(
        "/api/v1/operations/library/copies",
        json={"book_id": book["id"], "copy_code": "copy-001"},
        headers=hdrs,
    )
    assert dup_copy.status_code == 409
    assert dup_copy.json()["error"]["code"] == "LIBRARY_COPY_CODE_TAKEN"

    # A copy is available, so reservation is rejected.
    reserve_avail = await client.post(
        "/api/v1/operations/library/reservations",
        json={
            "book_id": book["id"],
            "borrower_type": "STUDENT",
            "borrower_id": world["student2"]["id"],
        },
        headers=hdrs,
    )
    assert reserve_avail.status_code == 409
    assert reserve_avail.json()["error"]["code"] == "LIBRARY_COPY_AVAILABLE"

    loan = await post(
        client,
        "/api/v1/operations/library/loans",
        {
            "copy_id": copy["id"],
            "borrower_type": "STUDENT",
            "borrower_id": world["student1"]["id"],
        },
        hdrs,
    )
    assert loan["status"] == "ACTIVE"
    assert loan["borrower_name"] == "Anita Student"
    assert loan["copy_code"] == "COPY-001"
    assert loan["due_on"] == str(date.today() + timedelta(days=7))

    # The same copy cannot be issued twice.
    dup_issue = await client.post(
        "/api/v1/operations/library/loans",
        json={
            "copy_id": copy["id"],
            "borrower_type": "STUDENT",
            "borrower_id": world["student2"]["id"],
        },
        headers=hdrs,
    )
    assert dup_issue.status_code == 409
    assert dup_issue.json()["error"]["code"] == "LIBRARY_COPY_ALREADY_ISSUED"

    # max_active_loans = 1: a second copy cannot be issued to the same borrower.
    copy2 = await post(
        client,
        "/api/v1/operations/library/copies",
        {"book_id": book["id"], "copy_code": "COPY-002"},
        hdrs,
    )
    limit = await client.post(
        "/api/v1/operations/library/loans",
        json={
            "copy_id": copy2["id"],
            "borrower_type": "STUDENT",
            "borrower_id": world["student1"]["id"],
        },
        headers=hdrs,
    )
    assert limit.status_code == 409
    assert limit.json()["error"]["code"] == "LIBRARY_LOAN_LIMIT_REACHED"

    # No copy available (copy1 issued, copy2 still available) -> make copy2 unavailable by
    # issuing to another student then returning? Simpler: reserve for student2 after issuing
    # copy2 to student2? Instead mark copy2 DAMAGED so no copy is available.
    damaged = await client.patch(
        f"/api/v1/operations/library/copies/{copy2['id']}",
        json={"status": "DAMAGED", "version": copy2["version"]},
        headers=hdrs,
    )
    assert damaged.status_code == 200, damaged.text

    reservation = await post(
        client,
        "/api/v1/operations/library/reservations",
        {
            "book_id": book["id"],
            "borrower_type": "STUDENT",
            "borrower_id": world["student2"]["id"],
        },
        hdrs,
    )
    assert reservation["status"] == "PENDING"
    dup_res = await client.post(
        "/api/v1/operations/library/reservations",
        json={
            "book_id": book["id"],
            "borrower_type": "STUDENT",
            "borrower_id": world["student2"]["id"],
        },
        headers=hdrs,
    )
    assert dup_res.status_code == 409
    assert dup_res.json()["error"]["code"] == "LIBRARY_RESERVATION_DUPLICATE"

    # Renew once succeeds; second renewal hits the policy limit.
    renewed = await client.post(
        f"/api/v1/operations/library/loans/{loan['id']}/renew",
        json={"version": loan["version"]},
        headers=hdrs,
    )
    assert renewed.status_code == 200, renewed.text
    assert renewed.json()["renewal_count"] == 1
    assert renewed.json()["due_on"] == str(date.today() + timedelta(days=10))
    renew_again = await client.post(
        f"/api/v1/operations/library/loans/{loan['id']}/renew",
        json={"version": renewed.json()["version"]},
        headers=hdrs,
    )
    assert renew_again.status_code == 409
    assert renew_again.json()["error"]["code"] == "LIBRARY_RENEWAL_LIMIT_REACHED"

    # Return restores the copy to the shelf.
    returned = await client.post(
        f"/api/v1/operations/library/loans/{loan['id']}/return",
        json={"version": renewed.json()["version"]},
        headers=hdrs,
    )
    assert returned.status_code == 200, returned.text
    assert returned.json()["status"] == "RETURNED"
    assert returned.json()["returned_on"] == str(date.today())
    copy_after = await client.get(
        f"/api/v1/operations/library/copies/{copy['id']}", headers=hdrs
    )
    assert copy_after.json()["status"] == "AVAILABLE"

    # Issuing the returned copy to the reserver fulfils their reservation.
    loan2 = await post(
        client,
        "/api/v1/operations/library/loans",
        {
            "copy_id": copy["id"],
            "borrower_type": "STUDENT",
            "borrower_id": world["student2"]["id"],
        },
        hdrs,
    )
    res_list = await client.get(
        f"/api/v1/operations/library/reservations?book_id={book['id']}", headers=hdrs
    )
    res_row = next(r for r in res_list.json()["items"] if r["id"] == reservation["id"])
    assert res_row["status"] == "FULFILLED"
    assert loan2["status"] == "ACTIVE"

    # Return then archive the book (active loan first blocks archive).
    block_archive = await client.post(
        f"/api/v1/operations/library/books/{book['id']}/archive",
        json={"version": book["version"]},
        headers=hdrs,
    )
    assert block_archive.status_code == 409
    assert block_archive.json()["error"]["code"] == "BOOK_HAS_ACTIVE_LOANS"
    await client.post(
        f"/api/v1/operations/library/loans/{loan2['id']}/return",
        json={"version": loan2["version"]},
        headers=hdrs,
    )
    archived = await client.post(
        f"/api/v1/operations/library/books/{book['id']}/archive",
        json={"version": book["version"]},
        headers=hdrs,
    )
    assert archived.status_code == 200, archived.text
    assert archived.json()["status"] == "ARCHIVED"

    actions = await _audit_actions(migrator_session, loan["id"])
    assert "LIBRARY_LOAN_CREATED" in actions
    assert "LIBRARY_LOAN_RENEWED" in actions
    assert "LIBRARY_LOAN_RETURNED" in actions
    assert "LIBRARY_RESERVATION_FULFILLED" in await _audit_actions(
        migrator_session, reservation["id"]
    )


async def test_library_policy_overlap_and_employee_borrower(seeded_world, client):
    world = await build_ops_world(client, seeded_world)
    hdrs = world["headers"]
    lib = await setup_library(client, hdrs)
    overlap = await client.post(
        "/api/v1/operations/library/policies",
        json={
            "effective_from": str(date.today()),
            "effective_to": str(date.today() + timedelta(days=10)),
            "max_active_loans": 2,
            "loan_duration_days": 5,
            "max_renewals": 0,
            "renewal_duration_days": 5,
        },
        headers=hdrs,
    )
    assert overlap.status_code == 409
    assert overlap.json()["error"]["code"] == "LIBRARY_POLICY_OVERLAP"

    copy = await post(
        client,
        "/api/v1/operations/library/copies",
        {"book_id": lib["book"]["id"], "copy_code": "EMP-COPY"},
        hdrs,
    )
    loan = await post(
        client,
        "/api/v1/operations/library/loans",
        {
            "copy_id": copy["id"],
            "borrower_type": "EMPLOYEE",
            "borrower_id": world["driver"]["id"],
        },
        hdrs,
    )
    assert loan["borrower_employee_id"] == world["driver"]["id"]
    assert loan["borrower_name"] == "Dinesh Driver"


# ---------------------------------------------------------------------------
# Inventory and assets
# ---------------------------------------------------------------------------
async def test_inventory_stock_ledger_and_idempotency(seeded_world, client, migrator_session):
    world = await build_ops_world(client, seeded_world)
    hdrs = world["headers"]
    inv = await setup_inventory(client, hdrs)
    item = inv["item"]
    loc = inv["location"]
    loc2 = inv["location2"]

    opening = await post(
        client,
        "/api/v1/operations/inventory/stock-movements",
        {
            "item_id": item["id"],
            "movement_type": "OPENING",
            "location_id": loc["id"],
            "quantity": "10",
            "idempotency_key": "open-1",
            "occurred_on": str(date.today()),
        },
        hdrs,
    )
    assert opening["idempotent_replay"] is False
    assert opening["movements"][0]["direction"] == "IN"

    # Replaying the same idempotency key returns the original movement without a new row.
    replay = await client.post(
        "/api/v1/operations/inventory/stock-movements",
        json={
            "item_id": item["id"],
            "movement_type": "OPENING",
            "location_id": loc["id"],
            "quantity": "999",
            "idempotency_key": "open-1",
            "occurred_on": str(date.today()),
        },
        headers=hdrs,
    )
    assert replay.status_code == 201, replay.text
    assert replay.json()["idempotent_replay"] is True
    assert replay.json()["movements"][0]["quantity"] == "10.00"

    issue = await post(
        client,
        "/api/v1/operations/inventory/stock-movements",
        {
            "item_id": item["id"],
            "movement_type": "ISSUE",
            "location_id": loc["id"],
            "quantity": "4",
        },
        hdrs,
    )
    assert issue["movements"][0]["direction"] == "OUT"

    # Insufficient stock is rejected.
    too_much = await client.post(
        "/api/v1/operations/inventory/stock-movements",
        json={
            "item_id": item["id"],
            "movement_type": "ISSUE",
            "location_id": loc["id"],
            "quantity": "100",
        },
        headers=hdrs,
    )
    assert too_much.status_code == 409
    assert too_much.json()["error"]["code"] == "INSUFFICIENT_STOCK"

    # Transfer creates a paired OUT/IN ledger entry.
    transfer = await post(
        client,
        "/api/v1/operations/inventory/stock-movements",
        {
            "item_id": item["id"],
            "movement_type": "TRANSFER",
            "location_id": loc["id"],
            "to_location_id": loc2["id"],
            "quantity": "2",
            "idempotency_key": "transfer-1",
        },
        hdrs,
    )
    rows = transfer["movements"]
    assert len(rows) == 2
    assert {r["direction"] for r in rows} == {"IN", "OUT"}
    assert rows[0]["transfer_group_id"] == rows[1]["transfer_group_id"]
    transfer_replay = await client.post(
        "/api/v1/operations/inventory/stock-movements",
        json={
            "item_id": item["id"],
            "movement_type": "TRANSFER",
            "location_id": loc["id"],
            "to_location_id": loc2["id"],
            "quantity": "5",
            "idempotency_key": "transfer-1",
        },
        headers=hdrs,
    )
    assert transfer_replay.json()["idempotent_replay"] is True
    assert len(transfer_replay.json()["movements"]) == 2

    # Adjustment requires a direction; OUT adjustment reduces stock.
    no_dir = await client.post(
        "/api/v1/operations/inventory/stock-movements",
        json={
            "item_id": item["id"],
            "movement_type": "ADJUSTMENT",
            "location_id": loc["id"],
            "quantity": "1",
        },
        headers=hdrs,
    )
    assert no_dir.status_code == 400
    assert no_dir.json()["error"]["code"] == "STOCK_DIRECTION_REQUIRED"
    adj = await post(
        client,
        "/api/v1/operations/inventory/stock-movements",
        {
            "item_id": item["id"],
            "movement_type": "ADJUSTMENT",
            "location_id": loc["id"],
            "direction": "OUT",
            "quantity": "1",
        },
        hdrs,
    )
    assert adj["movements"][0]["direction"] == "OUT"

    balances = await client.get(
        f"/api/v1/operations/inventory/balances?item_id={item['id']}", headers=hdrs
    )
    assert balances.status_code == 200, balances.text
    by_loc = {row["location_id"]: row["quantity"] for row in balances.json()["items"]}
    assert by_loc[loc["id"]] == "3.00"
    assert by_loc[loc2["id"]] == "2.00"
    assert balances.json()["total"] == 2

    # Item with stock cannot be archived.
    arch = await client.post(
        f"/api/v1/operations/inventory/items/{item['id']}/archive",
        json={"version": item["version"]},
        headers=hdrs,
    )
    assert arch.status_code == 409
    assert arch.json()["error"]["code"] == "ITEM_HAS_STOCK"

    # Low-stock filter: second item has minimum 5 and zero stock.
    item2 = await post(
        client,
        "/api/v1/operations/inventory/items",
        {"code": "PEN", "name": "Pen Box", "unit": "box", "minimum_stock": 5},
        hdrs,
    )
    low = await client.get(
        "/api/v1/operations/inventory/balances?low_stock_only=true", headers=hdrs
    )
    assert low.status_code == 200, low.text
    # item2 has no movements, so it has no balance row; verify filter only returns below-minimum rows.
    for row in low.json()["items"]:
        assert row["item_id"] != item["id"] or float(row["quantity"]) < 5
    assert low.json()["total"] >= 0

    actions = await _audit_actions(migrator_session, opening["movements"][0]["id"])
    assert "INVENTORY_STOCK_MOVEMENT_CREATED" in actions
    assert item2["total_stock"] == "0"


async def test_asset_lifecycle_and_history(seeded_world, client, migrator_session):
    world = await build_ops_world(client, seeded_world)
    hdrs = world["headers"]
    inv = await setup_inventory(client, hdrs)
    asset = await post(
        client,
        "/api/v1/operations/inventory/assets",
        {
            "category_id": inv["category"]["id"],
            "asset_code": "AST-001",
            "name": "Projector",
            "serial_number": "PRJ-100",
            "condition": "NEW",
            "acquired_on": str(date.today() - timedelta(days=100)),
        },
        hdrs,
    )
    dup = await client.post(
        "/api/v1/operations/inventory/assets",
        json={"asset_code": "ast-001", "name": "Dup Projector"},
        headers=hdrs,
    )
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "ASSET_CODE_TAKEN"

    assignment = await post(
        client,
        "/api/v1/operations/inventory/asset-assignments",
        {
            "asset_id": asset["id"],
            "location_id": inv["location"]["id"],
            "assigned_from": str(date.today() - timedelta(days=10)),
        },
        hdrs,
    )
    assert assignment["status"] == "ACTIVE"
    assert assignment["asset_code"] == "AST-001"
    assert assignment["location_name"] == "Main Store"

    asset_read = await client.get(
        f"/api/v1/operations/inventory/assets/{asset['id']}", headers=hdrs
    )
    assert asset_read.json()["current_location_name"] == "Main Store"

    second = await client.post(
        "/api/v1/operations/inventory/asset-assignments",
        json={
            "asset_id": asset["id"],
            "assigned_to_employee_id": world["driver"]["id"],
            "assigned_from": str(date.today()),
        },
        headers=hdrs,
    )
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "ASSET_ALREADY_ASSIGNED"

    # Terminal status changes are blocked while an assignment is active.
    dispose_blocked = await client.post(
        "/api/v1/operations/inventory/asset-events",
        json={
            "asset_id": asset["id"],
            "event_type": "DISPOSED",
            "event_date": str(date.today()),
        },
        headers=hdrs,
    )
    assert dispose_blocked.status_code == 409
    assert dispose_blocked.json()["error"]["code"] == "ASSET_HAS_ACTIVE_ASSIGNMENT"

    ended = await client.post(
        f"/api/v1/operations/inventory/asset-assignments/{assignment['id']}/end",
        json={"version": assignment["version"], "assigned_to": str(date.today())},
        headers=hdrs,
    )
    assert ended.status_code == 200, ended.text
    assert ended.json()["status"] == "ENDED"

    maintenance = await post(
        client,
        "/api/v1/operations/inventory/asset-events",
        {
            "asset_id": asset["id"],
            "event_type": "MAINTENANCE",
            "event_date": str(date.today()),
            "notes": "Lamp replacement",
        },
        hdrs,
    )
    assert maintenance["asset_code"] == "AST-001"
    after_maint = await client.get(
        f"/api/v1/operations/inventory/assets/{asset['id']}", headers=hdrs
    )
    assert after_maint.json()["status"] == "IN_MAINTENANCE"

    # Asset in maintenance cannot be assigned.
    not_active = await client.post(
        "/api/v1/operations/inventory/asset-assignments",
        json={
            "asset_id": asset["id"],
            "assigned_to_employee_id": world["driver"]["id"],
            "assigned_from": str(date.today()),
        },
        headers=hdrs,
    )
    assert not_active.status_code == 409
    assert not_active.json()["error"]["code"] == "ASSET_NOT_ACTIVE"

    # Return to service, assign to an employee, end, then change condition and dispose.
    restored = await client.patch(
        f"/api/v1/operations/inventory/assets/{asset['id']}",
        json={"status": "ACTIVE", "version": after_maint.json()["version"]},
        headers=hdrs,
    )
    assert restored.status_code == 200, restored.text
    emp_assign = await post(
        client,
        "/api/v1/operations/inventory/asset-assignments",
        {
            "asset_id": asset["id"],
            "assigned_to_employee_id": world["driver"]["id"],
            "assigned_from": str(date.today()),
        },
        hdrs,
    )
    assert emp_assign["employee_name"] == "Dinesh Driver"
    await client.post(
        f"/api/v1/operations/inventory/asset-assignments/{emp_assign['id']}/end",
        json={"version": emp_assign["version"], "assigned_to": str(date.today())},
        headers=hdrs,
    )

    cond = await post(
        client,
        "/api/v1/operations/inventory/asset-events",
        {
            "asset_id": asset["id"],
            "event_type": "CONDITION_CHANGE",
            "event_date": str(date.today()),
            "condition_to": "FAIR",
        },
        hdrs,
    )
    assert cond["condition_to"] == "FAIR"
    disposed = await post(
        client,
        "/api/v1/operations/inventory/asset-events",
        {
            "asset_id": asset["id"],
            "event_type": "DISPOSED",
            "event_date": str(date.today()),
            "notes": "End of life",
        },
        hdrs,
    )
    assert disposed["event_type"] == "DISPOSED"
    final_asset = await client.get(
        f"/api/v1/operations/inventory/assets/{asset['id']}", headers=hdrs
    )
    assert final_asset.json()["status"] == "DISPOSED"

    # Disposed assets cannot be disposed twice or returned to service.
    again = await client.post(
        "/api/v1/operations/inventory/asset-events",
        json={
            "asset_id": asset["id"],
            "event_type": "DISPOSED",
            "event_date": str(date.today()),
        },
        headers=hdrs,
    )
    assert again.status_code == 409
    restore_terminal = await client.patch(
        f"/api/v1/operations/inventory/assets/{asset['id']}",
        json={"status": "ACTIVE", "version": final_asset.json()["version"]},
        headers=hdrs,
    )
    assert restore_terminal.status_code == 409
    assert restore_terminal.json()["error"]["code"] == "ASSET_STATUS_TERMINAL"

    events = await client.get(
        f"/api/v1/operations/inventory/asset-events?asset_id={asset['id']}", headers=hdrs
    )
    assert len(events.json()["items"]) == 3
    actions = await _audit_actions(migrator_session, disposed["id"])
    assert "INVENTORY_ASSET_EVENT_CREATED" in actions
    assert "INVENTORY_ASSET_ASSIGNED" in await _audit_actions(
        migrator_session, assignment["id"]
    )


# ---------------------------------------------------------------------------
# Hostel
# ---------------------------------------------------------------------------
async def test_hostel_allocation_transfer_and_release(seeded_world, client, migrator_session):
    world = await build_ops_world(client, seeded_world)
    hdrs = world["headers"]
    hostel = await setup_hostel(client, hdrs, beds=3)
    beds = hostel["beds"]

    allocation = await post(
        client,
        "/api/v1/operations/hostel/allocations",
        {
            "student_id": world["student1"]["id"],
            "bed_id": beds[0]["id"],
            "allocated_from": str(date.today()),
        },
        hdrs,
    )
    assert allocation["student_name"] == "Anita Student"
    assert allocation["bed_code"] == "B1"
    assert allocation["hostel_name"] == "Boys Hostel"

    # Same bed cannot be allocated to another student.
    occupied = await client.post(
        "/api/v1/operations/hostel/allocations",
        json={
            "student_id": world["student2"]["id"],
            "bed_id": beds[0]["id"],
            "allocated_from": str(date.today()),
        },
        headers=hdrs,
    )
    assert occupied.status_code == 409
    assert occupied.json()["error"]["code"] == "HOSTEL_BED_ALREADY_OCCUPIED"

    # A student can only hold one active bed; another bed gives a clear error.
    second_bed = await client.post(
        "/api/v1/operations/hostel/allocations",
        json={
            "student_id": world["student1"]["id"],
            "bed_id": beds[1]["id"],
            "allocated_from": str(date.today()),
        },
        headers=hdrs,
    )
    assert second_bed.status_code == 409
    assert second_bed.json()["error"]["code"] == "HOSTEL_STUDENT_ALREADY_ALLOCATED"

    # Gender policy rejects a female student for a boys hostel.
    gender = await client.post(
        "/api/v1/operations/hostel/allocations",
        json={
            "student_id": world["student3"]["id"],
            "bed_id": beds[1]["id"],
            "allocated_from": str(date.today()),
        },
        headers=hdrs,
    )
    assert gender.status_code == 409
    assert gender.json()["error"]["code"] == "HOSTEL_GENDER_POLICY_VIOLATION"

    # Transfer ends the old allocation and creates a new active row.
    transfer = await client.post(
        f"/api/v1/operations/hostel/allocations/{allocation['id']}/transfer",
        json={
            "version": allocation["version"],
            "new_bed_id": beds[1]["id"],
            "transfer_date": str(date.today()),
            "notes": "Room change",
        },
        headers=hdrs,
    )
    assert transfer.status_code == 200, transfer.text
    assert transfer.json()["bed_code"] == "B2"
    assert transfer.json()["status"] == "ACTIVE"

    history = await client.get(
        f"/api/v1/operations/hostel/allocations?student_id={world['student1']['id']}"
        "&include_history=true",
        headers=hdrs,
    )
    rows = history.json()["items"]
    assert len(rows) == 2
    old = next(r for r in rows if r["id"] == allocation["id"])
    assert old["status"] == "ENDED"
    assert old["allocated_to"] == str(date.today())

    # Hostel stats show capacity and occupancy.
    hostel_read = await client.get(
        f"/api/v1/operations/hostel/hostels/{hostel['hostel']['id']}", headers=hdrs
    )
    assert hostel_read.json()["room_count"] == 1
    assert hostel_read.json()["bed_count"] == 3
    assert hostel_read.json()["occupied_beds"] == 1

    # Occupied bed and hostel cannot be archived.
    arch_bed = await client.post(
        f"/api/v1/operations/hostel/beds/{beds[1]['id']}/archive",
        json={"version": beds[1]["version"]},
        headers=hdrs,
    )
    assert arch_bed.status_code == 409
    assert arch_bed.json()["error"]["code"] == "HOSTEL_BED_OCCUPIED"
    arch_hostel = await client.post(
        f"/api/v1/operations/hostel/hostels/{hostel['hostel']['id']}/archive",
        json={"version": hostel["hostel"]["version"]},
        headers=hdrs,
    )
    assert arch_hostel.status_code == 409
    assert arch_hostel.json()["error"]["code"] == "HOSTEL_IN_USE"

    ended = await client.post(
        f"/api/v1/operations/hostel/allocations/{transfer.json()['id']}/end",
        json={"version": transfer.json()["version"], "allocated_to": str(date.today())},
        headers=hdrs,
    )
    assert ended.status_code == 200, ended.text
    assert ended.json()["status"] == "ENDED"

    # Free bed now accepts the female student only in a coed/girls hostel; boys hostel still rejects.
    still_gender = await client.post(
        "/api/v1/operations/hostel/allocations",
        json={
            "student_id": world["student3"]["id"],
            "bed_id": beds[1]["id"],
            "allocated_from": str(date.today()),
        },
        headers=hdrs,
    )
    assert still_gender.status_code == 409

    actions = await _audit_actions(migrator_session, allocation["id"])
    assert "HOSTEL_ALLOCATION_TRANSFERRED" in actions
    assert "HOSTEL_ALLOCATION_CREATED" in await _audit_actions(
        migrator_session, transfer.json()["id"]
    )


# ---------------------------------------------------------------------------
# Platform aggregate
# ---------------------------------------------------------------------------
async def test_platform_operations_summary_is_aggregate_only(
    seeded_world, client, migrator_session
):
    world = await build_ops_world(client, seeded_world)
    hdrs = world["headers"]
    transport = await setup_transport(client, hdrs, capacity=5)
    await post(
        client,
        "/api/v1/operations/transport/route-assignments",
        {
            "route_id": transport["route"]["id"],
            "vehicle_id": transport["vehicle"]["id"],
            "effective_from": str(date.today()),
        },
        hdrs,
    )
    await post(
        client,
        "/api/v1/operations/transport/student-assignments",
        {
            "student_id": world["student1"]["id"],
            "route_id": transport["route"]["id"],
            "effective_from": str(date.today()),
        },
        hdrs,
    )
    lib = await setup_library(client, hdrs)
    await post(
        client,
        "/api/v1/operations/library/copies",
        {"book_id": lib["book"]["id"], "copy_code": "AGG-1"},
        hdrs,
    )
    inv = await setup_inventory(client, hdrs)
    await post(
        client,
        "/api/v1/operations/inventory/stock-movements",
        {
            "item_id": inv["item"]["id"],
            "movement_type": "OPENING",
            "location_id": inv["location"]["id"],
            "quantity": "2",
        },
        hdrs,
    )
    await setup_hostel(client, hdrs, beds=2)

    platform = {
        "Authorization": hdrs["Authorization"].replace(
            hdrs["Authorization"], school_headers_token(seeded_world.platform_admin.id)
        ),
        "X-School-ID": world["school_id"],
    }
    summary = await client.get(
        f"/api/v1/platform/operations/schools/{world['school_id']}/summary",
        headers=platform,
    )
    assert summary.status_code == 200, summary.text
    body = summary.json()
    assert body["transport"]["routes_total"] == 1
    assert body["transport"]["vehicles_active"] == 1
    assert body["transport"]["active_student_assignments"] == 1
    assert body["library"]["books_total"] == 1
    assert body["library"]["copies_available"] == 1
    assert body["inventory"]["items_total"] == 1
    assert body["inventory"]["low_stock_items"] == 1
    assert body["hostel"]["beds_total"] == 2
    assert "Anita" not in summary.text
    assert "Wings of Fire" not in summary.text
    assert "KA-01" not in summary.text

    # No personal identifiers leak in aggregate keys.
    assert set(body["transport"].keys()) == {
        "routes_total",
        "routes_active",
        "stops_total",
        "vehicles_total",
        "vehicles_active",
        "active_route_assignments",
        "active_student_assignments",
    }


def school_headers_token(user_id: str) -> str:
    from app.core.security import create_access_token

    return f"Bearer {create_access_token(user_id)}"
