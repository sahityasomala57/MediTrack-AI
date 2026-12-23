"""Password hashing (Argon2id) and JWT token helpers."""

from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from jwt import InvalidTokenError
from pwdlib import PasswordHash

from app.config import settings

_password_hasher = PasswordHash.recommended()


def hash_password(password: str) -> str:
    """Hash a plain-text password using Argon2id."""
    return _password_hasher.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plain-text password against an Argon2id hash."""
    return _password_hasher.verify(plain_password, hashed_password)


def _require_secret_key() -> str:
    """Return the configured JWT secret key or fail closed if unset."""
    if not settings.SECRET_KEY or not settings.SECRET_KEY.strip():
        raise RuntimeError("SECRET_KEY is not configured in the environment.")
    return settings.SECRET_KEY


def create_access_token(
    subject: str,
    expires_delta: timedelta | None = None,
) -> tuple[str, int]:
    """Create a signed JWT access token and return (token, expires_in_seconds)."""
    secret_key = _require_secret_key()
    delta = expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    now = datetime.now(UTC)
    expire = now + delta

    payload: dict[str, Any] = {
        "sub": subject,
        "iat": now,
        "exp": expire,
    }
    token = jwt.encode(payload, secret_key, algorithm=settings.JWT_ALGORITHM)
    return token, int(delta.total_seconds())


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode and validate a signed JWT access token.

    Raises ValueError for invalid, expired, or malformed tokens.
    """
    secret_key = _require_secret_key()
    try:
        payload = jwt.decode(
            token,
            secret_key,
            algorithms=[settings.JWT_ALGORITHM],
            options={"require": ["sub", "exp"]},
        )
    except InvalidTokenError as exc:
        raise ValueError("Invalid or expired token.") from exc

    if not isinstance(payload.get("sub"), str) or not payload["sub"]:
        raise ValueError("Invalid token subject.")
    return payload
