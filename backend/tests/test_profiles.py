"""Async API tests for personal user profile and family profile endpoints."""

from collections.abc import AsyncIterator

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
    assert connected, "Local MongoDB must be running to execute profile tests."

    await get_collection("users").delete_many({})
    await get_collection("family_profiles").delete_many({})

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


@pytest.mark.asyncio
async def test_unauthenticated_requests_rejected(client: AsyncClient) -> None:
    fake_id = "507f1f77bcf86cd799439011"
    assert (await client.get("/users/profile")).status_code == 401
    assert (await client.put("/users/profile", json={"full_name": "Nope"})).status_code == 401
    assert (await client.post("/family-profiles", json={"full_name": "Mom", "relationship": "Mother"})).status_code == 401
    assert (await client.get("/family-profiles")).status_code == 401
    assert (await client.get(f"/family-profiles/{fake_id}")).status_code == 401
    assert (await client.put(f"/family-profiles/{fake_id}", json={"full_name": "Updated"})).status_code == 401
    assert (await client.delete(f"/family-profiles/{fake_id}")).status_code == 401


@pytest.mark.asyncio
async def test_get_and_update_personal_profile(client: AsyncClient) -> None:
    user, headers = await _register_and_login(
        client,
        full_name="Alice Smith",
        email="alice@example.com",
    )

    # Retrieve initial profile
    get_resp = await client.get("/users/profile", headers=headers)
    assert get_resp.status_code == 200
    profile = get_resp.json()
    assert profile["id"] == user["id"]
    assert profile["full_name"] == "Alice Smith"
    assert profile["email"] == "alice@example.com"
    assert profile["phone_number"] is None
    assert "created_at" in profile
    assert "hashed_password" not in profile

    # Update allowed fields
    put_resp = await client.put(
        "/users/profile",
        headers=headers,
        json={"full_name": "Alice Johnson", "phone_number": "+1 555-123-4567"},
    )
    assert put_resp.status_code == 200
    updated = put_resp.json()
    assert updated["full_name"] == "Alice Johnson"
    assert updated["phone_number"] == "+1 555-123-4567"
    assert updated["email"] == "alice@example.com"
    assert "hashed_password" not in updated

    # Disallowed/unknown fields rejected
    bad_resp = await client.put(
        "/users/profile",
        headers=headers,
        json={"email": "hacked@example.com"},
    )
    assert bad_resp.status_code == 422


@pytest.mark.asyncio
async def test_family_profile_crud_lifecycle(client: AsyncClient) -> None:
    user, headers = await _register_and_login(
        client,
        full_name="Bob Lee",
        email="bob@example.com",
    )

    # Create
    create_resp = await client.post(
        "/family-profiles",
        headers=headers,
        json={
            "full_name": "Carol Lee",
            "relationship": "Mother",
            "date_of_birth": "1962-04-15",
            "gender": "Female",
            "phone_number": "+1 555-234-5678",
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    profile_id = created["id"]
    assert created["owner_user_id"] == user["id"]
    assert created["full_name"] == "Carol Lee"
    assert created["relationship"] == "Mother"
    assert created["date_of_birth"] == "1962-04-15"
    assert created["gender"] == "Female"
    assert created["phone_number"] == "+1 555-234-5678"
    assert "created_at" in created and "updated_at" in created

    # Reject client-supplied owner_user_id
    inject_resp = await client.post(
        "/family-profiles",
        headers=headers,
        json={
            "full_name": "Dave Lee",
            "relationship": "Father",
            "owner_user_id": "507f1f77bcf86cd799439011",
        },
    )
    assert inject_resp.status_code == 422

    # List
    list_resp = await client.get("/family-profiles", headers=headers)
    assert list_resp.status_code == 200
    items = list_resp.json()
    assert len(items) == 1
    assert items[0]["id"] == profile_id

    # Retrieve single
    get_resp = await client.get(f"/family-profiles/{profile_id}", headers=headers)
    assert get_resp.status_code == 200
    assert get_resp.json()["id"] == profile_id

    # Update
    update_resp = await client.put(
        f"/family-profiles/{profile_id}",
        headers=headers,
        json={"full_name": "Carol M. Lee", "phone_number": "+1 555-999-0000"},
    )
    assert update_resp.status_code == 200
    updated = update_resp.json()
    assert updated["full_name"] == "Carol M. Lee"
    assert updated["phone_number"] == "+1 555-999-0000"
    assert updated["relationship"] == "Mother"

    # Delete
    del_resp = await client.delete(f"/family-profiles/{profile_id}", headers=headers)
    assert del_resp.status_code == 204

    # Confirm deleted
    after_del = await client.get(f"/family-profiles/{profile_id}", headers=headers)
    assert after_del.status_code == 404


@pytest.mark.asyncio
async def test_family_profile_cross_user_isolation(client: AsyncClient) -> None:
    _, headers_a = await _register_and_login(
        client,
        full_name="User A",
        email="usera@example.com",
    )
    _, headers_b = await _register_and_login(
        client,
        full_name="User B",
        email="userb@example.com",
    )

    create_resp = await client.post(
        "/family-profiles",
        headers=headers_a,
        json={"full_name": "Private Relative", "relationship": "Spouse"},
    )
    assert create_resp.status_code == 201
    profile_id = create_resp.json()["id"]

    # User B must not see User A's profile in list
    list_b = await client.get("/family-profiles", headers=headers_b)
    assert list_b.status_code == 200
    assert list_b.json() == []

    # User B gets 404 for GET, PUT, and DELETE
    assert (await client.get(f"/family-profiles/{profile_id}", headers=headers_b)).status_code == 404
    assert (
        await client.put(
            f"/family-profiles/{profile_id}",
            headers=headers_b,
            json={"full_name": "Tampered"},
        )
    ).status_code == 404
    assert (await client.delete(f"/family-profiles/{profile_id}", headers=headers_b)).status_code == 404

    # User A still has the intact profile
    check_a = await client.get(f"/family-profiles/{profile_id}", headers=headers_a)
    assert check_a.status_code == 200
    assert check_a.json()["full_name"] == "Private Relative"


@pytest.mark.asyncio
async def test_invalid_profile_object_ids_return_400(client: AsyncClient) -> None:
    _, headers = await _register_and_login(
        client,
        full_name="Eve Park",
        email="eve@example.com",
    )

    assert (await client.get("/family-profiles/not-a-valid-id", headers=headers)).status_code == 400
    assert (
        await client.put(
            "/family-profiles/not-a-valid-id",
            headers=headers,
            json={"full_name": "Updated"},
        )
    ).status_code == 400
    assert (await client.delete("/family-profiles/not-a-valid-id", headers=headers)).status_code == 400
