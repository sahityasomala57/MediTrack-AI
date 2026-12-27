"""Lightweight, privacy-safe Prometheus metrics middleware and helpers.

Exposes bounded-cardinality HTTP and AI metrics without importing heavy ML
packages or storing raw URLs, IDs, query strings, prompts, responses, or PII.
"""

import hmac
import logging
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import Request, Response, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import settings

logger = logging.getLogger(__name__)

_SAFE_MODEL_RE = re.compile(r"[^A-Za-z0-9._:/-]")
_ALLOWED_PROVIDERS = frozenset({"groq", "openrouter", "unknown"})
_ALLOWED_OUTCOMES = frozenset({"success", "error"})
_UNMATCHED_ROUTE = "__unmatched__"

_METRICS_AVAILABLE = False
_REGISTRY: Any = None
_CONTENT_TYPE_LATEST = "text/plain; version=0.0.4; charset=utf-8"
_generate_latest: Callable[[Any], bytes] | None = None

_HTTP_REQUESTS_TOTAL: Any = None
_HTTP_REQUEST_DURATION: Any = None
_HTTP_IN_PROGRESS: Any = None
_AI_REQUESTS_TOTAL: Any = None
_AI_REQUEST_DURATION: Any = None

try:
    from prometheus_client import (
        CONTENT_TYPE_LATEST as _PROM_CONTENT_TYPE,
        CollectorRegistry,
        Counter,
        Gauge,
        Histogram,
        generate_latest as _prom_generate_latest,
    )

    _REGISTRY = CollectorRegistry()
    _CONTENT_TYPE_LATEST = _PROM_CONTENT_TYPE
    _generate_latest = _prom_generate_latest

    _HTTP_REQUESTS_TOTAL = Counter(
        "meditrack_http_requests_total",
        "Total HTTP requests handled by MediTrack AI API.",
        labelnames=("method", "route", "status_code"),
        registry=_REGISTRY,
    )
    _HTTP_REQUEST_DURATION = Histogram(
        "meditrack_http_request_duration_seconds",
        "HTTP request latency in seconds.",
        labelnames=("method", "route"),
        buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
        registry=_REGISTRY,
    )
    _HTTP_IN_PROGRESS = Gauge(
        "meditrack_http_requests_in_progress",
        "HTTP requests currently in progress.",
        labelnames=("method", "route"),
        registry=_REGISTRY,
    )
    _AI_REQUESTS_TOTAL = Counter(
        "meditrack_ai_requests_total",
        "Total AI assistant LLM requests by provider, model, fallback flag, and outcome.",
        labelnames=("provider", "model", "fallback", "outcome"),
        registry=_REGISTRY,
    )
    _AI_REQUEST_DURATION = Histogram(
        "meditrack_ai_request_duration_seconds",
        "AI assistant LLM request latency in seconds.",
        labelnames=("provider", "model", "fallback", "outcome"),
        buckets=(0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 20.0, 30.0),
        registry=_REGISTRY,
    )
    _METRICS_AVAILABLE = True
except Exception as exc:
    logger.warning(
        "Prometheus metrics initialization unavailable (%s); continuing without metrics.",
        type(exc).__name__,
    )


def metrics_available() -> bool:
    """Return True if prometheus-client initialized successfully."""
    return _METRICS_AVAILABLE


def _normalize_route_label(request: Request) -> str:
    """Return the matched FastAPI route template or a fixed unmatched sentinel.

    Never returns raw paths, IDs, query parameters, or user-supplied values.
    """
    route = request.scope.get("route")
    template = getattr(route, "path", None)
    if isinstance(template, str) and template.startswith("/"):
        return template
    return _UNMATCHED_ROUTE


def _normalize_model_label(model: str | None) -> str:
    if not model:
        return "unknown"
    cleaned = _SAFE_MODEL_RE.sub("_", str(model).strip())[:80]
    return cleaned or "unknown"


def record_ai_request(
    *,
    provider: str,
    model: str | None,
    fallback: bool,
    outcome: str,
    duration_seconds: float,
) -> None:
    """Record a bounded, privacy-safe AI request metric without risking the caller."""
    if not settings.METRICS_ENABLED or not _METRICS_AVAILABLE:
        return
    try:
        safe_provider = provider.strip().lower() if isinstance(provider, str) else "unknown"
        if safe_provider not in _ALLOWED_PROVIDERS:
            safe_provider = "unknown"
        safe_outcome = outcome.strip().lower() if isinstance(outcome, str) else "error"
        if safe_outcome not in _ALLOWED_OUTCOMES:
            safe_outcome = "error"
        safe_fallback = "true" if fallback else "false"
        safe_model = _normalize_model_label(model)
        safe_duration = max(0.0, float(duration_seconds))

        _AI_REQUESTS_TOTAL.labels(
            provider=safe_provider,
            model=safe_model,
            fallback=safe_fallback,
            outcome=safe_outcome,
        ).inc()
        _AI_REQUEST_DURATION.labels(
            provider=safe_provider,
            model=safe_model,
            fallback=safe_fallback,
            outcome=safe_outcome,
        ).observe(safe_duration)
    except Exception:
        pass


def _is_metrics_authorized(request: Request) -> bool:
    expected = settings.METRICS_TOKEN.strip()
    if not expected:
        return True
    auth_header = request.headers.get("authorization", "")
    parts = auth_header.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return False
    provided = parts[1].strip()
    return hmac.compare_digest(
        provided.encode("utf-8"),
        expected.encode("utf-8"),
    )


def build_metrics_response(request: Request) -> Response:
    """Serve Prometheus exposition text with feature-flag and optional bearer-token guards."""
    if not settings.METRICS_ENABLED:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={"detail": "Metrics endpoint is disabled."},
        )
    if not _METRICS_AVAILABLE or _generate_latest is None or _REGISTRY is None:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "Metrics collection is unavailable."},
        )
    if not _is_metrics_authorized(request):
        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"detail": "Invalid or missing metrics bearer token."},
            headers={"WWW-Authenticate": "Bearer"},
        )
    payload = _generate_latest(_REGISTRY)
    return Response(content=payload, media_type=_CONTENT_TYPE_LATEST)


class PrometheusMetricsMiddleware(BaseHTTPMiddleware):
    """Record request count, latency, and in-flight gauge without recording /metrics."""

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if (
            not settings.METRICS_ENABLED
            or not _METRICS_AVAILABLE
            or request.url.path == "/metrics"
        ):
            return await call_next(request)

        method = request.method.upper()
        # Use a safe label before routing, then resolve the matched route template after.
        pre_route = _normalize_route_label(request)
        _HTTP_IN_PROGRESS.labels(method=method, route=pre_route).inc()
        start = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        finally:
            duration = max(0.0, time.perf_counter() - start)
            _HTTP_IN_PROGRESS.labels(method=method, route=pre_route).dec()
            route_label = _normalize_route_label(request)
            _HTTP_REQUESTS_TOTAL.labels(
                method=method,
                route=route_label,
                status_code=str(status_code),
            ).inc()
            _HTTP_REQUEST_DURATION.labels(
                method=method,
                route=route_label,
            ).observe(duration)
