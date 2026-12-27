"""Shared setup helpers for School Operations tests."""
from __future__ import annotations

from datetime import date, timedelta

from tests.hr_helpers import create_employee, create_person, school_auth


async def post(client, path: str, body: dict, headers: dict, expect: int = 201) -> dict:
    resp = await client.post(path, json=body, headers=headers)
    assert resp.status_code == expect, f"POST {path} -> {resp.status_code}: {resp.text}"
    return resp.json()


async def create_student(
    client,
    headers: dict,
    admission_number: str,
    *,
    first_name: str = "Test",
    last_name: str = "Student",
    gender: str | None = None,
) -> dict:
    person_body: dict = {"first_name": first_name, "last_name": last_name}
    if gender:
        person_body["gender"] = gender
    person = await post(client, "/api/v1/persons", person_body, headers)
    return await post(
        client,
        "/api/v1/students",
        {
            "person_id": person["id"],
            "admission_number": admission_number,
            "admission_date": str(date.today() - timedelta(days=30)),
        },
        headers,
    )


async def build_ops_world(client, seeded_world) -> dict:
    admin_id = seeded_world.school_admin_a1.id
    sid = seeded_world.school_a1_id
    hdrs = school_auth(admin_id, sid)

    student1 = await create_student(
        client, hdrs, "OPS-S-001", first_name="Anita", last_name="Student", gender="MALE"
    )
    student2 = await create_student(
        client, hdrs, "OPS-S-002", first_name="Rahul", last_name="Student", gender="MALE"
    )
    student3 = await create_student(
        client, hdrs, "OPS-S-003", first_name="Meera", last_name="Student", gender="FEMALE"
    )
    driver_person = await create_person(client, hdrs, "Dinesh", "Driver")
    driver = await create_employee(client, hdrs, driver_person["id"], code="OPS-DRV-1")
    attendant_person = await create_person(client, hdrs, "Lata", "Attendant")
    attendant = await create_employee(
        client, hdrs, attendant_person["id"], code="OPS-ATT-1"
    )
    return {
        "admin_id": admin_id,
        "school_id": sid,
        "org_id": seeded_world.org_a_id,
        "headers": hdrs,
        "student1": student1,
        "student2": student2,
        "student3": student3,
        "driver": driver,
        "attendant": attendant,
    }


async def setup_transport(client, hdrs: dict, *, capacity: int = 2) -> dict:
    route = await post(
        client,
        "/api/v1/operations/transport/routes",
        {"code": "R-1", "name": "North Route"},
        hdrs,
    )
    stop1 = await post(
        client,
        "/api/v1/operations/transport/stops",
        {"route_id": route["id"], "name": "Main Gate", "sequence_no": 1},
        hdrs,
    )
    stop2 = await post(
        client,
        "/api/v1/operations/transport/stops",
        {"route_id": route["id"], "name": "Market", "sequence_no": 2},
        hdrs,
    )
    vehicle = await post(
        client,
        "/api/v1/operations/transport/vehicles",
        {"registration_number": "KA-01-AB-1234", "capacity": capacity},
        hdrs,
    )
    return {"route": route, "stops": [stop1, stop2], "vehicle": vehicle}


async def setup_library(client, hdrs: dict) -> dict:
    policy = await post(
        client,
        "/api/v1/operations/library/policies",
        {
            "effective_from": str(date.today() - timedelta(days=2)),
            "effective_to": str(date.today() + timedelta(days=400)),
            "max_active_loans": 1,
            "loan_duration_days": 7,
            "max_renewals": 1,
            "renewal_duration_days": 3,
            "allow_reservations": True,
        },
        hdrs,
    )
    book = await post(
        client,
        "/api/v1/operations/library/books",
        {"title": "Wings of Fire", "author": "A P J Abdul Kalam", "isbn": "9788173711466"},
        hdrs,
    )
    return {"policy": policy, "book": book}


async def setup_inventory(client, hdrs: dict) -> dict:
    category = await post(
        client,
        "/api/v1/operations/inventory/categories",
        {"code": "STAT", "name": "Stationery"},
        hdrs,
    )
    location = await post(
        client,
        "/api/v1/operations/inventory/locations",
        {"code": "STORE", "name": "Main Store"},
        hdrs,
    )
    location2 = await post(
        client,
        "/api/v1/operations/inventory/locations",
        {"code": "LAB", "name": "Science Lab"},
        hdrs,
    )
    item = await post(
        client,
        "/api/v1/operations/inventory/items",
        {
            "category_id": category["id"],
            "code": "CHALK",
            "name": "Chalk Box",
            "unit": "box",
            "minimum_stock": 5,
        },
        hdrs,
    )
    return {
        "category": category,
        "location": location,
        "location2": location2,
        "item": item,
    }


async def setup_hostel(client, hdrs: dict, *, beds: int = 2) -> dict:
    hostel = await post(
        client,
        "/api/v1/operations/hostel/hostels",
        {"code": "H1", "name": "Boys Hostel", "gender_policy": "BOYS"},
        hdrs,
    )
    room = await post(
        client,
        "/api/v1/operations/hostel/rooms",
        {
            "hostel_id": hostel["id"],
            "building_name": "Block A",
            "floor": 1,
            "room_number": "101",
        },
        hdrs,
    )
    bed_rows = []
    for index in range(beds):
        bed_rows.append(
            await post(
                client,
                "/api/v1/operations/hostel/beds",
                {"room_id": room["id"], "bed_code": f"B{index + 1}"},
                hdrs,
            )
        )
    return {"hostel": hostel, "room": room, "beds": bed_rows}
