"""Async API tests for Medicine Management, stock tracking, and expiry filtering."""

from collections.abc import AsyncIterator
from datetime import date, timedelta

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.config import settings
from app.database import (
    _manager,
    close_mongodb_connection,
    connect_to_mongodb,
    get_collection,
)
from app.main import app

TEST_DATABASE_NAME = "meditrack_ai_test"


@pytest_asyncio.fixture
async def client() -> AsyncIterator[AsyncClient]:
    """Yield an AsyncClient wired to a clean, isolated test MongoDB database."""
    original_db_name = settings.DATABASE_NAME
    original_secret = settings.SECRET_KEY

    settings.DATABASE_NAME = TEST_DATABASE_NAME
    if not settings.SECRET_KEY:
        settings.SECRET_KEY = "test-only-ephemeral-secret-key-do-not-use-in-prod"

    await close_mongodb_connection()
    connected = await connect_to_mongodb()
    assert connected, "Local MongoDB must be running to execute medicine tests."

    await get_collection("users").delete_many({})
    await get_collection("family_profiles").delete_many({})
    await get_collection("medicines").delete_many({})

    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            yield ac
    finally:
        if _manager.client is not None:
            await _manager.client.drop_database(TEST_DATABASE_NAME)
        await close_mongodb_connection()
        settings.DATABASE_NAME = original_db_name
        settings.SECRET_KEY = original_secret


async def _register_and_login(
    client: AsyncClient,
    full_name: str,
    email: str,
    password: str = "StrongPassword!123",
) -> tuple[dict[str, str], dict[str, str]]:
    reg_resp = await client.post(
        "/auth/register",
        json={
            "full_name": full_name,
            "email": email,
            "password": password,
            "confirm_password": password,
        },
    )
    assert reg_resp.status_code == 201
    login_resp = await client.post(
        "/auth/login",
        json={"email": email, "password": password},
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["access_token"]
    return reg_resp.json(), {"Authorization": f"Bearer {token}"}


def _medicine_payload(**overrides: object) -> dict[str, object]:
    today = date.today()
    base: dict[str, object] = {
        "name": "ExampleMed A",
        "generic_name": "Generic A",
        "category": "Sample Category",
        "dosage_strength": "500 mg",
        "dosage_instructions": "Take exactly as prescribed",
        "frequency": "Twice daily",
        "duration": "7 days",
        "start_date": today.isoformat(),
        "end_date": (today + timedelta(days=7)).isoformat(),
        "stock_quantity": 20,
        "stock_unit": "tablets",
        "low_stock_threshold": 5,
        "expiry_date": (today + timedelta(days=120)).isoformat(),
        "notes": "Stored as entered by user",
        "status": "Active",
        "data_source": "user_entered",
    }
    base.update(overrides)
    return base


@pytest.mark.asyncio
async def test_unauthenticated_medicine_requests_rejected(
    client: AsyncClient,
) -> None:
    fake_id = "507f1f77bcf86cd799439011"
    assert (await client.post("/medicines", json=_medicine_payload())).status_code == 401
    assert (await client.get("/medicines")).status_code == 401
    assert (await client.get("/medicines/stock/low")).status_code == 401
    assert (await client.get("/medicines/expiring")).status_code == 401
    assert (await client.get(f"/medicines/{fake_id}")).status_code == 401
    assert (await client.put(f"/medicines/{fake_id}", json={"name": "X"})).status_code == 401
    assert (await client.patch(f"/medicines/{fake_id}/stock", json={"quantity_change": 1})).status_code == 401
    assert (await client.patch(f"/medicines/{fake_id}/status", json={"status": "Completed"})).status_code == 401
    assert (await client.delete(f"/medicines/{fake_id}")).status_code == 401


@pytest.mark.asyncio
async def test_medicine_crud_filtering_and_status(client: AsyncClient) -> None:
    user, headers = await _register_and_login(
        client,
        full_name="Test Owner",
        email="owner@example.com",
    )

    # Create owned family profile
    fp_resp = await client.post(
        "/family-profiles",
        headers=headers,
        json={"full_name": "Parent Profile", "relationship": "Mother"},
    )
    assert fp_resp.status_code == 201
    profile_id = fp_resp.json()["id"]

    # Add medicine linked to family profile
    create_resp = await client.post(
        "/medicines",
        headers=headers,
        json=_medicine_payload(
            name="Vitamin Sample",
            family_profile_id=profile_id,
        ),
    )
    assert create_resp.status_code == 201
    med = create_resp.json()
    med_id = med["id"]
    assert med["owner_user_id"] == user["id"]
    assert med["family_profile_id"] == profile_id
    assert med["status"] == "Active"
    assert med["is_low_stock"] is False
    assert "safety_note" in med

    # Reject client-supplied owner_user_id
    inject_resp = await client.post(
        "/medicines",
        headers=headers,
        json=_medicine_payload(owner_user_id="507f1f77bcf86cd799439011"),
    )
    assert inject_resp.status_code == 422

    # Add second medicine without family profile
    await client.post(
        "/medicines",
        headers=headers,
        json=_medicine_payload(name="Allergy Sample", status="Discontinued"),
    )

    # List all
    all_resp = await client.get("/medicines", headers=headers)
    assert all_resp.status_code == 200
    assert len(all_resp.json()) == 2

    # Filter by name
    by_name = await client.get("/medicines", headers=headers, params={"name": "vitamin"})
    assert by_name.status_code == 200
    assert len(by_name.json()) == 1
    assert by_name.json()[0]["id"] == med_id

    # Filter by family profile
    by_profile = await client.get(
        "/medicines",
        headers=headers,
        params={"family_profile_id": profile_id},
    )
    assert by_profile.status_code == 200
    assert len(by_profile.json()) == 1
    assert by_profile.json()[0]["id"] == med_id

    # Filter by status
    by_status = await client.get(
        "/medicines",
        headers=headers,
        params={"status": "Discontinued"},
    )
    assert by_status.status_code == 200
    assert len(by_status.json()) == 1
    assert by_status.json()[0]["name"] == "Allergy Sample"

    # Get single
    single = await client.get(f"/medicines/{med_id}", headers=headers)
    assert single.status_code == 200
    assert single.json()["id"] == med_id

    # Update details
    upd = await client.put(
        f"/medicines/{med_id}",
        headers=headers,
        json={"notes": "Updated note", "low_stock_threshold": 10},
    )
    assert upd.status_code == 200
    assert upd.json()["notes"] == "Updated note"
    assert upd.json()["low_stock_threshold"] == 10

    # Update status explicitly
    status_upd = await client.patch(
        f"/medicines/{med_id}/status",
        headers=headers,
        json={"status": "Completed"},
    )
    assert status_upd.status_code == 200
    assert status_upd.json()["status"] == "Completed"

    # Delete
    del_resp = await client.delete(f"/medicines/{med_id}", headers=headers)
    assert del_resp.status_code == 204
    assert (await client.get(f"/medicines/{med_id}", headers=headers)).status_code == 404


@pytest.mark.asyncio
async def test_stock_management_and_low_stock_filter(client: AsyncClient) -> None:
    _, headers = await _register_and_login(
        client,
        full_name="Stock User",
        email="stock@example.com",
    )

    resp = await client.post(
        "/medicines",
        headers=headers,
        json=_medicine_payload(name="Tracked Med", stock_quantity=10, low_stock_threshold=5),
    )
    med_id = resp.json()["id"]

    # Add stock (+5 -> 15)
    add_resp = await client.patch(
        f"/medicines/{med_id}/stock",
        headers=headers,
        json={"quantity_change": 5},
    )
    assert add_resp.status_code == 200
    assert add_resp.json()["stock_quantity"] == 15
    assert add_resp.json()["is_low_stock"] is False

    # Prevent negative stock (-20 from 15 -> 400)
    neg_resp = await client.patch(
        f"/medicines/{med_id}/stock",
        headers=headers,
        json={"quantity_change": -20},
    )
    assert neg_resp.status_code == 400

    # Remove stock (-10 -> 5, now at low_stock_threshold)
    rem_resp = await client.patch(
        f"/medicines/{med_id}/stock",
        headers=headers,
        json={"quantity_change": -10},
    )
    assert rem_resp.status_code == 200
    assert rem_resp.json()["stock_quantity"] == 5
    assert rem_resp.json()["is_low_stock"] is True

    # Low-stock endpoint returns the medicine
    low_resp = await client.get("/medicines/stock/low", headers=headers)
    assert low_resp.status_code == 200
    assert [m["id"] for m in low_resp.json()] == [med_id]

    # Set absolute stock above threshold (12)
    set_resp = await client.patch(
        f"/medicines/{med_id}/stock",
        headers=headers,
        json={"stock_quantity": 12},
    )
    assert set_resp.status_code == 200
    assert set_resp.json()["stock_quantity"] == 12

    low_after = await client.get("/medicines/stock/low", headers=headers)
    assert low_after.status_code == 200
    assert low_after.json() == []


@pytest.mark.asyncio
async def test_expiring_medicines_filter_excludes_already_expired(
    client: AsyncClient,
) -> None:
    _, headers = await _register_and_login(
        client,
        full_name="Expiry User",
        email="expiry@example.com",
    )
    today = date.today()

    await client.post(
        "/medicines",
        headers=headers,
        json=_medicine_payload(
            name="Already Expired",
            expiry_date=(today - timedelta(days=2)).isoformat(),
        ),
    )
    soon_resp = await client.post(
        "/medicines",
        headers=headers,
        json=_medicine_payload(
            name="Expiring In 10 Days",
            expiry_date=(today + timedelta(days=10)).isoformat(),
        ),
    )
    await client.post(
        "/medicines",
        headers=headers,
        json=_medicine_payload(
            name="Expiring In 90 Days",
            expiry_date=(today + timedelta(days=90)).isoformat(),
        ),
    )

    exp_30 = await client.get("/medicines/expiring", headers=headers, params={"days": 30})
    assert exp_30.status_code == 200
    names_30 = [m["name"] for m in exp_30.json()]
    assert names_30 == ["Expiring In 10 Days"]
    assert exp_30.json()[0]["id"] == soon_resp.json()["id"]

    exp_100 = await client.get("/medicines/expiring", headers=headers, params={"days": 100})
    assert exp_100.status_code == 200
    names_100 = [m["name"] for m in exp_100.json()]
    assert names_100 == ["Expiring In 10 Days", "Expiring In 90 Days"]


@pytest.mark.asyncio
async def test_cross_user_isolation_and_foreign_family_profile_blocked(
    client: AsyncClient,
) -> None:
    _, headers_a = await _register_and_login(
        client,
        full_name="User A",
        email="med_a@example.com",
    )
    _, headers_b = await _register_and_login(
        client,
        full_name="User B",
        email="med_b@example.com",
    )

    fp_a = await client.post(
        "/family-profiles",
        headers=headers_a,
        json={"full_name": "A's Family", "relationship": "Spouse"},
    )
    fp_a_id = fp_a.json()["id"]

    med_a = await client.post(
        "/medicines",
        headers=headers_a,
        json=_medicine_payload(name="Private Med", family_profile_id=fp_a_id),
    )
    med_a_id = med_a.json()["id"]

    # User B cannot link a medicine to User A's family profile
    cross_link = await client.post(
        "/medicines",
        headers=headers_b,
        json=_medicine_payload(name="Sneaky Med", family_profile_id=fp_a_id),
    )
    assert cross_link.status_code == 404

    # User B cannot see, read, update, stock-adjust, status-change, or delete User A's medicine
    assert (await client.get("/medicines", headers=headers_b)).json() == []
    assert (await client.get(f"/medicines/{med_a_id}", headers=headers_b)).status_code == 404
    assert (
        await client.put(
            f"/medicines/{med_a_id}",
            headers=headers_b,
            json={"name": "Tampered"},
        )
    ).status_code == 404
    assert (
        await client.patch(
            f"/medicines/{med_a_id}/stock",
            headers=headers_b,
            json={"quantity_change": 100},
        )
    ).status_code == 404
    assert (
        await client.patch(
            f"/medicines/{med_a_id}/status",
            headers=headers_b,
            json={"status": "Discontinued"},
        )
    ).status_code == 404
    assert (await client.delete(f"/medicines/{med_a_id}", headers=headers_b)).status_code == 404


@pytest.mark.asyncio
async def test_invalid_medicine_ids_return_400(client: AsyncClient) -> None:
    _, headers = await _register_and_login(
        client,
        full_name="Invalid ID User",
        email="invalidid@example.com",
    )

    assert (await client.get("/medicines/bad-id", headers=headers)).status_code == 400
    assert (await client.put("/medicines/bad-id", headers=headers, json={"name": "X"})).status_code == 400
    assert (
        await client.patch(
            "/medicines/bad-id/stock",
            headers=headers,
            json={"quantity_change": 1},
        )
    ).status_code == 400
    assert (
        await client.patch(
            "/medicines/bad-id/status",
            headers=headers,
            json={"status": "Completed"},
        )
    ).status_code == 400
    assert (await client.delete("/medicines/bad-id", headers=headers)).status_code == 400
