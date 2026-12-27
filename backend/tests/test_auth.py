"""Tests for Supabase Auth JWKS verification, profile sync, and user isolation.

Uses an ephemeral RSA key pair and an in-memory async MongoDB collection fake so
tests run completely independently of real Supabase credentials, external network
access, or a production MongoDB database.
"""

from collections.abc import AsyncIterator
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import jwt
import pytest
import pytest_asyncio
from bson import ObjectId
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.config import settings
from app.main import app
from app.routes.auth import get_current_user
from app.utils.security import reset_jwk_client_cache

TEST_SUPABASE_URL = "https://test-project.supabase.co"
TEST_ISSUER = f"{TEST_SUPABASE_URL}/auth/v1"
TEST_JWKS_URL = f"{TEST_ISSUER}/.well-known/jwks.json"
TEST_AUDIENCE = "authenticated"

# Ephemeral RSA key pairs generated per test session (never real secrets)
_PRIMARY_PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_PRIMARY_PUBLIC_KEY = _PRIMARY_PRIVATE_KEY.public_key()
_WRONG_PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _sign_supabase_jwt(
    *,
    sub: str | None = None,
    email: str = "patient@example.com",
    full_name: str = "Jane Doe",
    issuer: str = TEST_ISSUER,
    audience: str = TEST_AUDIENCE,
    expires_delta: timedelta = timedelta(hours=1),
    private_key: Any = _PRIMARY_PRIVATE_KEY,
    algorithm: str = "RS256",
) -> str:
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": sub if sub is not None else str(uuid4()),
        "email": email,
        "user_metadata": {"full_name": full_name},
        "role": "authenticated",
        "aud": audience,
        "iss": issuer,
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
    }
    if algorithm == "HS256":
        return jwt.encode(payload, "symmetric-attacker-secret-not-jwks-32b", algorithm="HS256")
    return jwt.encode(payload, private_key, algorithm=algorithm, headers={"kid": "test-kid-1"})


class _FakeInsertResult:
    def __init__(self, inserted_id: Any) -> None:
        self.inserted_id = inserted_id


class _FakeDeleteResult:
    def __init__(self, deleted_count: int) -> None:
        self.deleted_count = deleted_count


class _FakeCursor:
    def __init__(self, docs: list[dict[str, Any]]) -> None:
        self._docs = docs

    def sort(self, field: str, direction: int = 1) -> "_FakeCursor":
        self._docs.sort(key=lambda d: str(d.get(field, "")), reverse=direction < 0)
        return self

    async def to_list(self, length: int | None = None) -> list[dict[str, Any]]:
        items = self._docs if length is None else self._docs[:length]
        return [deepcopy(item) for item in items]


def _matches(doc: dict[str, Any], query: dict[str, Any]) -> bool:
    for key, expected in query.items():
        if isinstance(expected, dict) and "$exists" in expected:
            exists = key in doc
            if exists != bool(expected["$exists"]):
                return False
        elif doc.get(key) != expected:
            return False
    return True


def _apply_projection(doc: dict[str, Any], projection: dict[str, int] | None) -> dict[str, Any]:
    copied = deepcopy(doc)
    if not projection:
        return copied
    excludes = {k for k, v in projection.items() if v == 0}
    if excludes:
        return {k: v for k, v in copied.items() if k not in excludes}
    includes = {k for k, v in projection.items() if v == 1}
    includes.add("_id")
    return {k: v for k, v in copied.items() if k in includes}


class _FakeCollection:
    def __init__(self, unique_fields: tuple[str, ...] = ()) -> None:
        self.docs: list[dict[str, Any]] = []
        self.unique_fields = unique_fields

    async def find_one(
        self,
        query: dict[str, Any],
        projection: dict[str, int] | None = None,
    ) -> dict[str, Any] | None:
        for doc in self.docs:
            if _matches(doc, query):
                return _apply_projection(doc, projection)
        return None

    def find(self, query: dict[str, Any]) -> _FakeCursor:
        return _FakeCursor([doc for doc in self.docs if _matches(doc, query)])

    async def insert_one(self, doc: dict[str, Any]) -> _FakeInsertResult:
        for field in self.unique_fields:
            val = doc.get(field)
            if val is not None and any(d.get(field) == val for d in self.docs):
                raise DuplicateKeyError(f"Duplicate value for {field}")
        stored = deepcopy(doc)
        stored.setdefault("_id", ObjectId())
        self.docs.append(stored)
        return _FakeInsertResult(stored["_id"])

    async def find_one_and_update(
        self,
        query: dict[str, Any],
        update: dict[str, Any],
        projection: dict[str, int] | None = None,
        return_document: Any = ReturnDocument.BEFORE,
    ) -> dict[str, Any] | None:
        for doc in self.docs:
            if _matches(doc, query):
                before = deepcopy(doc)
                if "$set" in update:
                    doc.update(deepcopy(update["$set"]))
                target = doc if return_document == ReturnDocument.AFTER else before
                return _apply_projection(target, projection)
        return None

    async def delete_one(self, query: dict[str, Any]) -> _FakeDeleteResult:
        for idx, doc in enumerate(self.docs):
            if _matches(doc, query):
                del self.docs[idx]
                return _FakeDeleteResult(1)
        return _FakeDeleteResult(0)


class _FakeJWKClient:
    def get_signing_key_from_jwt(self, _token: str) -> Any:
        return SimpleNamespace(key=_PRIMARY_PUBLIC_KEY)


@pytest_asyncio.fixture
async def auth_env() -> AsyncIterator[tuple[AsyncClient, dict[str, _FakeCollection]]]:
    """Provide an AsyncClient wired to mocked Supabase JWKS and in-memory collections."""
    collections: dict[str, _FakeCollection] = {
        "users": _FakeCollection(unique_fields=("email", "supabase_user_id")),
        "family_profiles": _FakeCollection(),
        "medicines": _FakeCollection(),
        "prescriptions": _FakeCollection(),
        "reminders": _FakeCollection(),
        "notifications": _FakeCollection(),
        "medication_logs": _FakeCollection(),
        "chat_history": _FakeCollection(),
        "assistant_feedback": _FakeCollection(),
    }

    orig_url = settings.SUPABASE_URL
    orig_jwks = settings.SUPABASE_JWKS_URL
    orig_iss = settings.SUPABASE_JWT_ISSUER
    orig_aud = settings.SUPABASE_JWT_AUDIENCE

    settings.SUPABASE_URL = TEST_SUPABASE_URL
    settings.SUPABASE_JWKS_URL = TEST_JWKS_URL
    settings.SUPABASE_JWT_ISSUER = TEST_ISSUER
    settings.SUPABASE_JWT_AUDIENCE = TEST_AUDIENCE
    reset_jwk_client_cache()

    fake_get_col = lambda name: collections.setdefault(name, _FakeCollection())

    with (
        patch("app.utils.security.get_jwk_client", return_value=_FakeJWKClient()),
        patch("app.services.auth_service.get_collection", side_effect=fake_get_col),
        patch("app.services.profile_service.get_collection", side_effect=fake_get_col),
        patch("app.services.medicine_service.get_collection", side_effect=fake_get_col),
    ):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            yield client, collections

    settings.SUPABASE_URL = orig_url
    settings.SUPABASE_JWKS_URL = orig_jwks
    settings.SUPABASE_JWT_ISSUER = orig_iss
    settings.SUPABASE_JWT_AUDIENCE = orig_aud
    reset_jwk_client_cache()


@pytest.mark.asyncio
async def test_health_endpoints_still_available(
    auth_env: tuple[AsyncClient, dict[str, _FakeCollection]],
) -> None:
    client, _ = auth_env
    assert (await client.get("/")).status_code == 200
    assert (await client.get("/health")).status_code == 200
    assert (await client.get("/docs")).status_code == 200


@pytest.mark.asyncio
async def test_legacy_register_and_login_routes_removed(
    auth_env: tuple[AsyncClient, dict[str, _FakeCollection]],
) -> None:
    client, _ = auth_env
    reg = await client.post("/auth/register", json={"email": "a@b.com"})
    login = await client.post("/auth/login", json={"email": "a@b.com", "password": "pw"})
    assert reg.status_code == 404
    assert login.status_code == 404


@pytest.mark.asyncio
async def test_valid_supabase_token_auto_provisions_and_updates_profile(
    auth_env: tuple[AsyncClient, dict[str, _FakeCollection]],
) -> None:
    client, collections = auth_env
    user_uuid = str(uuid4())
    token = _sign_supabase_jwt(sub=user_uuid, email="asha@example.com", full_name="Asha Rao")
    headers = {"Authorization": f"Bearer {token}"}

    me = await client.get("/auth/me", headers=headers)
    assert me.status_code == 200
    me_data = me.json()
    assert me_data["id"] == user_uuid
    assert me_data["email"] == "asha@example.com"
    assert me_data["full_name"] == "Asha Rao"
    assert len(collections["users"].docs) == 1
    assert collections["users"].docs[0]["supabase_user_id"] == user_uuid
    assert "hashed_password" not in collections["users"].docs[0]

    # /users/profile works with UUID (no ObjectId crash) and updates fields cleanly
    prof = await client.get("/users/profile", headers=headers)
    assert prof.status_code == 200
    assert prof.json()["id"] == user_uuid

    upd = await client.put(
        "/users/profile",
        headers=headers,
        json={"full_name": "Asha Sharma", "phone_number": "+91 98765 43210"},
    )
    assert upd.status_code == 200
    assert upd.json()["full_name"] == "Asha Sharma"
    assert upd.json()["phone_number"] == "+91 98765 43210"
    assert upd.json()["id"] == user_uuid


@pytest.mark.asyncio
async def test_existing_legacy_user_record_is_linked_and_preserved(
    auth_env: tuple[AsyncClient, dict[str, _FakeCollection]],
) -> None:
    client, collections = auth_env
    created = datetime(2025, 1, 15, tzinfo=UTC)
    await collections["users"].insert_one(
        {
            "email": "legacy@example.com",
            "full_name": "Legacy Patient",
            "phone_number": "+91 90000 11111",
            "hashed_password": "$argon2id$legacy-unused-value",
            "created_at": created,
        }
    )

    supa_uuid = str(uuid4())
    token = _sign_supabase_jwt(sub=supa_uuid, email="LEGACY@example.com", full_name="New Name")
    resp = await client.get("/users/profile", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == supa_uuid
    assert data["full_name"] == "Legacy Patient"
    assert data["phone_number"] == "+91 90000 11111"
    assert "hashed_password" not in data
    assert len(collections["users"].docs) == 1
    assert collections["users"].docs[0]["supabase_user_id"] == supa_uuid


@pytest.mark.asyncio
async def test_missing_expired_invalid_tokens_rejected(
    auth_env: tuple[AsyncClient, dict[str, _FakeCollection]],
) -> None:
    client, _ = auth_env

    # Missing header
    assert (await client.get("/auth/me")).status_code == 401
    assert (await client.get("/users/profile")).status_code == 401

    # Malformed token
    assert (
        await client.get("/auth/me", headers={"Authorization": "Bearer not.a.jwt"})
    ).status_code == 401

    # Expired token
    expired = _sign_supabase_jwt(expires_delta=timedelta(seconds=-30))
    assert (
        await client.get("/auth/me", headers={"Authorization": f"Bearer {expired}"})
    ).status_code == 401

    # Wrong issuer
    wrong_iss = _sign_supabase_jwt(issuer="https://evil.example.com/auth/v1")
    assert (
        await client.get("/auth/me", headers={"Authorization": f"Bearer {wrong_iss}"})
    ).status_code == 401

    # Wrong audience
    wrong_aud = _sign_supabase_jwt(audience="anon")
    assert (
        await client.get("/auth/me", headers={"Authorization": f"Bearer {wrong_aud}"})
    ).status_code == 401

    # Invalid signature (signed with untrusted RSA key)
    bad_sig = _sign_supabase_jwt(private_key=_WRONG_PRIVATE_KEY)
    assert (
        await client.get("/auth/me", headers={"Authorization": f"Bearer {bad_sig}"})
    ).status_code == 401

    # Symmetric HS256 algorithm confusion attempt
    hs256_token = _sign_supabase_jwt(algorithm="HS256")
    assert (
        await client.get("/auth/me", headers={"Authorization": f"Bearer {hs256_token}"})
    ).status_code == 401

    # Non-UUID subject claim
    non_uuid = _sign_supabase_jwt(sub="507f1f77bcf86cd799439011")
    assert (
        await client.get("/auth/me", headers={"Authorization": f"Bearer {non_uuid}"})
    ).status_code == 401


@pytest.mark.asyncio
async def test_unconfigured_supabase_fails_closed_503(
    auth_env: tuple[AsyncClient, dict[str, _FakeCollection]],
) -> None:
    client, _ = auth_env
    token = _sign_supabase_jwt()

    orig_url = settings.SUPABASE_URL
    orig_jwks = settings.SUPABASE_JWKS_URL
    orig_iss = settings.SUPABASE_JWT_ISSUER
    settings.SUPABASE_URL = ""
    settings.SUPABASE_JWKS_URL = ""
    settings.SUPABASE_JWT_ISSUER = ""
    try:
        resp = await client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 503
    finally:
        settings.SUPABASE_URL = orig_url
        settings.SUPABASE_JWKS_URL = orig_jwks
        settings.SUPABASE_JWT_ISSUER = orig_iss


@pytest.mark.asyncio
async def test_cross_user_isolation_for_records_and_no_owner_spoofing(
    auth_env: tuple[AsyncClient, dict[str, _FakeCollection]],
) -> None:
    client, _ = auth_env
    user_a = str(uuid4())
    user_b = str(uuid4())
    headers_a = {"Authorization": f"Bearer {_sign_supabase_jwt(sub=user_a, email='a@example.com', full_name='User A')}"}
    headers_b = {"Authorization": f"Bearer {_sign_supabase_jwt(sub=user_b, email='b@example.com', full_name='User B')}"}

    # User A creates a medicine and a family profile
    med_resp = await client.post(
        "/medicines",
        headers=headers_a,
        json={"name": "Metformin", "dosage_strength": "500 mg", "stock_quantity": 30},
    )
    assert med_resp.status_code == 201
    med_a = med_resp.json()
    assert med_a["owner_user_id"] == user_a

    fp_resp = await client.post(
        "/family-profiles",
        headers=headers_a,
        json={"full_name": "Parent A", "relationship": "Mother"},
    )
    assert fp_resp.status_code == 201
    fp_a = fp_resp.json()
    assert fp_a["owner_user_id"] == user_a

    # User B cannot see, update, or delete User A's records
    assert (await client.get("/medicines", headers=headers_b)).json() == []
    assert (await client.get(f"/medicines/{med_a['id']}", headers=headers_b)).status_code == 404
    assert (
        await client.put(f"/medicines/{med_a['id']}", headers=headers_b, json={"name": "Hijacked"})
    ).status_code == 404
    assert (await client.delete(f"/medicines/{med_a['id']}", headers=headers_b)).status_code == 404

    assert (await client.get("/family-profiles", headers=headers_b)).json() == []
    assert (await client.get(f"/family-profiles/{fp_a['id']}", headers=headers_b)).status_code == 404
    assert (await client.delete(f"/family-profiles/{fp_a['id']}", headers=headers_b)).status_code == 404

    # Attempting to supply another user's owner_user_id in request body is rejected
    spoof = await client.post(
        "/medicines",
        headers=headers_b,
        json={"name": "SpoofMed", "owner_user_id": user_a},
    )
    assert spoof.status_code == 422


def _iter_api_routes(routes: list[Any]) -> list[APIRoute]:
    collected: list[APIRoute] = []
    for route in routes:
        if isinstance(route, APIRoute):
            collected.append(route)
        original = getattr(route, "original_router", None)
        if original is not None:
            collected.extend(_iter_api_routes(list(getattr(original, "routes", []))))
    return collected


def _has_dependency(dependant: Any, target: Any) -> bool:
    for dep in getattr(dependant, "dependencies", []):
        if dep.call is target or _has_dependency(dep, target):
            return True
    return False


def test_all_domain_routes_depend_on_get_current_user() -> None:
    """Confirm every non-public API route enforces the shared Supabase auth dependency."""
    public_paths = {
        "/",
        "/health",
        "/health/database",
        "/health/ready",
        "/docs",
        "/docs/oauth2-redirect",
        "/redoc",
        "/openapi.json",
    }
    checked = 0
    for route in _iter_api_routes(list(app.routes)):
        if route.path in public_paths:
            continue
        if route.path == "/internal/scheduler/tick":
            # Cron-only endpoint protected by X-Scheduler-Secret header (fails closed 503/403)
            header_names = {h.name for h in route.dependant.header_params}
            assert "x_scheduler_secret" in header_names or "x-scheduler-secret" in header_names
            continue
        if route.path == "/metrics":
            # Prometheus scrape endpoint (guarded by METRICS_ENABLED + optional METRICS_TOKEN; no PII)
            continue
        assert _has_dependency(route.dependant, get_current_user), (
            f"Route {route.path} missing get_current_user dependency"
        )
        checked += 1
    assert checked >= 30
