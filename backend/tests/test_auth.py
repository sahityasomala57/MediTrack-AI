"""Async API tests for JWT authentication using a dedicated test database."""

from collections.abc import AsyncIterator
from datetime import timedelta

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
from app.utils.security import create_access_token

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
    assert connected, "Local MongoDB must be running to execute auth tests."

    # Guarantee a clean users collection before each test
    await get_collection("users").delete_many({})

    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            yield ac
    finally:
        # Clean up test database completely without touching real data
        if _manager.client is not None:
            await _manager.client.drop_database(TEST_DATABASE_NAME)
        await close_mongodb_connection()
        settings.DATABASE_NAME = original_db_name
        settings.SECRET_KEY = original_secret


def _sample_user(email: str = "patient@example.com") -> dict[str, str]:
    return {
        "full_name": "Jane Doe",
        "email": email,
        "password": "StrongPassword!123",
        "confirm_password": "StrongPassword!123",
    }


@pytest.mark.asyncio
async def test_existing_health_endpoints(client: AsyncClient) -> None:
    root_resp = await client.get("/")
    assert root_resp.status_code == 200
    assert root_resp.json()["application"] == "MediTrack AI"

    health_resp = await client.get("/health")
    assert health_resp.status_code == 200
    assert health_resp.json()["status"] == "ok"

    docs_resp = await client.get("/docs")
    assert docs_resp.status_code == 200


@pytest.mark.asyncio
async def test_register_user_success_and_hashes_password(
    client: AsyncClient,
) -> None:
    payload = _sample_user()
    resp = await client.post("/auth/register", json=payload)

    assert resp.status_code == 201
    data = resp.json()
    assert data["full_name"] == "Jane Doe"
    assert data["email"] == "patient@example.com"
    assert "id" in data and len(data["id"]) > 0
    assert "created_at" in data
    assert "password" not in data
    assert "hashed_password" not in data

    # Verify stored password is an Argon2 hash, never plain text
    stored = await get_collection("users").find_one({"email": "patient@example.com"})
    assert stored is not None
    assert stored["hashed_password"] != payload["password"]
    assert stored["hashed_password"].startswith("$argon2")


@pytest.mark.asyncio
async def test_register_password_mismatch_returns_422(client: AsyncClient) -> None:
    payload = _sample_user()
    payload["confirm_password"] = "DifferentPassword!456"

    resp = await client.post("/auth/register", json=payload)
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_register_duplicate_email_returns_409(client: AsyncClient) -> None:
    payload = _sample_user("dup@example.com")
    first = await client.post("/auth/register", json=payload)
    assert first.status_code == 201

    # Case-insensitive duplicate check
    dup_payload = _sample_user("DUP@Example.com")
    second = await client.post("/auth/register", json=dup_payload)
    assert second.status_code == 409


@pytest.mark.asyncio
async def test_login_success_returns_jwt(client: AsyncClient) -> None:
    reg = _sample_user("login@example.com")
    await client.post("/auth/register", json=reg)

    resp = await client.post(
        "/auth/login",
        json={"email": "login@example.com", "password": reg["password"]},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["token_type"] == "bearer"
    assert isinstance(data["access_token"], str) and len(data["access_token"]) > 20
    assert data["expires_in"] > 0


@pytest.mark.asyncio
async def test_login_invalid_password_returns_401(client: AsyncClient) -> None:
    reg = _sample_user("wrongpw@example.com")
    await client.post("/auth/register", json=reg)

    resp = await client.post(
        "/auth/login",
        json={"email": "wrongpw@example.com", "password": "WrongPassword!999"},
    )
    assert resp.status_code == 401
    assert resp.json()["detail"] == "Invalid email or password."


@pytest.mark.asyncio
async def test_login_unknown_email_returns_401(client: AsyncClient) -> None:
    resp = await client.post(
        "/auth/login",
        json={"email": "missing@example.com", "password": "SomePassword!123"},
    )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_me_endpoint_with_valid_token(client: AsyncClient) -> None:
    reg = _sample_user("me@example.com")
    reg_resp = await client.post("/auth/register", json=reg)
    created_user = reg_resp.json()

    login_resp = await client.post(
        "/auth/login",
        json={"email": "me@example.com", "password": reg["password"]},
    )
    token = login_resp.json()["access_token"]

    me_resp = await client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_resp.status_code == 200
    me_data = me_resp.json()
    assert me_data["id"] == created_user["id"]
    assert me_data["email"] == "me@example.com"
    assert me_data["full_name"] == "Jane Doe"
    assert "hashed_password" not in me_data


@pytest.mark.asyncio
async def test_me_endpoint_missing_invalid_and_expired_tokens(
    client: AsyncClient,
) -> None:
    # Missing token
    missing = await client.get("/auth/me")
    assert missing.status_code == 401

    # Invalid token
    invalid = await client.get(
        "/auth/me",
        headers={"Authorization": "Bearer not.a.valid.jwt"},
    )
    assert invalid.status_code == 401

    # Expired token
    expired_token, _ = create_access_token(
        subject="507f1f77bcf86cd799439011",
        expires_delta=timedelta(seconds=-10),
    )
    expired = await client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert expired.status_code == 401
