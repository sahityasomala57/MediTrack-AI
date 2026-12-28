"""Security headers and sliding-window rate-limiting middleware."""

import time
from collections import OrderedDict, deque
from collections.abc import Awaitable, Callable

from fastapi import Request, Response, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import settings

_RATE_BUCKETS: OrderedDict[str, deque[float]] = OrderedDict()
_EXEMPT_PATHS = {"/", "/health", "/health/database", "/health/ready", "/metrics", "/docs", "/redoc", "/openapi.json"}


def reset_rate_limiter() -> None:
    """Clear rate limiter buckets (useful for test isolation)."""
    _RATE_BUCKETS.clear()


def _resolve_client_ip(request: Request) -> str:
    """Determine client IP safely without blindly trusting X-Forwarded-For."""
    peer_ip = request.client.host if request.client else "unknown"
    trusted_proxies = settings.trusted_proxy_ips_set
    if not trusted_proxies or peer_ip not in trusted_proxies:
        return peer_ip

    forwarded = request.headers.get("x-forwarded-for", "")
    if not forwarded:
        return peer_ip

    hops = [part.strip() for part in forwarded.split(",") if part.strip()]
    for hop in reversed(hops):
        if hop not in trusted_proxies:
            return hop
    return peer_ip


def _prune_rate_buckets(now: float, window_seconds: float, max_buckets: int) -> None:
    """Evict expired buckets and enforce a strict upper bound on tracked clients."""
    expired_keys = [
        key
        for key, dq in _RATE_BUCKETS.items()
        if not dq or (now - dq[-1]) > window_seconds
    ]
    for key in expired_keys:
        _RATE_BUCKETS.pop(key, None)

    while len(_RATE_BUCKETS) >= max_buckets and _RATE_BUCKETS:
        _RATE_BUCKETS.popitem(last=False)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach standard HTTP security headers to all API responses."""

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), geolocation=(), microphone=(self)")
        response.headers.setdefault("X-API-Version", settings.APP_VERSION)
        if settings.ENVIRONMENT.strip().lower() == "production":
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Lightweight per-client sliding-window rate limiter."""

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if not settings.RATE_LIMIT_ENABLED or request.url.path in _EXEMPT_PATHS or request.method == "OPTIONS":
            return await call_next(request)

        now = time.monotonic()
        window_seconds = 60.0
        max_buckets = max(1, settings.RATE_LIMIT_MAX_BUCKETS)
        client_ip = _resolve_client_ip(request)

        is_auth_or_ai = any(
            request.url.path.startswith(prefix)
            for prefix in ("/auth/", "/assistant/", "/prescriptions/upload", "/labels/scan")
        )
        limit = settings.RATE_LIMIT_AUTH_PER_MINUTE if is_auth_or_ai else settings.RATE_LIMIT_PER_MINUTE
        bucket_key = f"{client_ip}:{'strict' if is_auth_or_ai else 'general'}"

        if bucket_key not in _RATE_BUCKETS and len(_RATE_BUCKETS) >= max_buckets:
            _prune_rate_buckets(now, window_seconds, max_buckets)

        bucket = _RATE_BUCKETS.get(bucket_key)
        if bucket is None:
            bucket = deque()
            _RATE_BUCKETS[bucket_key] = bucket
        else:
            _RATE_BUCKETS.move_to_end(bucket_key)

        while bucket and now - bucket[0] > window_seconds:
            bucket.popleft()

        if len(bucket) >= limit:
            retry_after = max(1, int(window_seconds - (now - bucket[0])))
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={"detail": "Too many requests. Please wait a moment and try again."},
                headers={"Retry-After": str(retry_after)},
            )

        bucket.append(now)
        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(limit)
        response.headers["X-RateLimit-Remaining"] = str(max(0, limit - len(bucket)))
        return response
