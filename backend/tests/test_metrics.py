"""Tests for lightweight Prometheus metrics middleware, endpoint, and AI metrics."""

import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.middleware import metrics as metrics_mod
from app.services import assistant_service


def test_metrics_endpoint_returns_valid_prometheus_output_and_excludes_self(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "METRICS_ENABLED", True)
    monkeypatch.setattr(settings, "METRICS_TOKEN", "")
    client = TestClient(app)

    # Trigger a normal request and a 404 request with a fake ID in the path
    assert client.get("/health").status_code == 200
    assert client.get("/nonexistent/660000000000000000000099?email=secret@example.com").status_code == 404

    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert "text/plain" in resp.headers["content-type"]
    body = resp.text

    assert "meditrack_http_requests_total" in body
    assert "meditrack_http_request_duration_seconds" in body
    assert "meditrack_http_requests_in_progress" in body
    assert 'route="/health"' in body
    assert 'route="__unmatched__"' in body
    # Never leak raw paths, IDs, query params, or emails as metric labels
    assert "660000000000000000000099" not in body
    assert "secret@example.com" not in body
    # /metrics must not count itself
    assert 'route="/metrics"' not in body


def test_metrics_disabled_returns_404_and_health_still_works(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "METRICS_ENABLED", False)
    client = TestClient(app)

    assert client.get("/metrics").status_code == 404
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"


def test_metrics_bearer_token_protection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "METRICS_ENABLED", True)
    monkeypatch.setattr(settings, "METRICS_TOKEN", "super-secret-scrape-token")
    client = TestClient(app)

    # Missing token -> 401
    r_missing = client.get("/metrics")
    assert r_missing.status_code == 401
    assert r_missing.headers.get("www-authenticate") == "Bearer"
    assert "super-secret-scrape-token" not in r_missing.text

    # Invalid token -> 401
    r_wrong = client.get("/metrics", headers={"Authorization": "Bearer wrong-token"})
    assert r_wrong.status_code == 401
    assert "super-secret-scrape-token" not in r_wrong.text

    # Valid token -> 200
    r_ok = client.get("/metrics", headers={"Authorization": "Bearer super-secret-scrape-token"})
    assert r_ok.status_code == 200
    assert "meditrack_http_requests_total" in r_ok.text
    assert "super-secret-scrape-token" not in r_ok.text


def test_metrics_unavailable_returns_503_without_breaking_health(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "METRICS_ENABLED", True)
    monkeypatch.setattr(metrics_mod, "_METRICS_AVAILABLE", False)
    client = TestClient(app)

    assert client.get("/metrics").status_code == 503
    assert client.get("/health").status_code == 200


@pytest.mark.asyncio
async def test_ai_metrics_record_bounded_labels_and_fallback_without_pii(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "METRICS_ENABLED", True)
    monkeypatch.setattr(settings, "METRICS_TOKEN", "")
    monkeypatch.setattr(settings, "AI_PRIMARY_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "fake-groq-key")
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "fake-openrouter-key")

    sensitive_prompt = "Patient Alice takes Metformin 500mg prescription rx-999"
    with (
        patch.object(
            assistant_service,
            "call_groq_llm",
            new=AsyncMock(side_effect=HTTPException(status_code=503, detail="groq down")),
        ),
        patch.object(
            assistant_service,
            "call_openrouter_llm",
            new=AsyncMock(return_value="Educational answer about timing."),
        ),
        patch.object(
            assistant_service,
            "get_last_used_model",
            return_value="meta-llama/llama-3.3-70b-instruct:free",
        ),
    ):
        text, provider, model, used_fallback = await assistant_service.call_llm_with_fallback(sensitive_prompt)

    assert text == "Educational answer about timing."
    assert provider == "openrouter"
    assert used_fallback is True
    assert model == "meta-llama/llama-3.3-70b-instruct:free"

    body = TestClient(app).get("/metrics").text
    assert 'meditrack_ai_requests_total{fallback="false",model="llama-3.3-70b-versatile",outcome="error",provider="groq"}' in body
    assert 'meditrack_ai_requests_total{fallback="true",model="meta-llama/llama-3.3-70b-instruct:free",outcome="success",provider="openrouter"}' in body
    assert "meditrack_ai_request_duration_seconds" in body
    # Zero PII / prompt / response / API key leakage
    for forbidden in ("Alice", "Metformin", "rx-999", "fake-groq-key", "fake-openrouter-key", "Educational answer"):
        assert forbidden not in body


def test_metrics_startup_imports_no_heavy_ml_modules() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    script = (
        "import os, sys;"
        "os.environ['ENVIRONMENT'] = 'production';"
        "os.environ['RAG_MODE'] = 'lexical';"
        "os.environ['RAG_STARTUP_SYNC_ENABLED'] = 'false';"
        "os.environ['OCR_ENABLE_LOCAL_TROCR'] = 'false';"
        "os.environ['METRICS_ENABLED'] = 'true';"
        "import app.main;"
        "from fastapi.testclient import TestClient;"
        "c = TestClient(app.main.app);"
        "assert c.get('/health').status_code == 200;"
        "assert c.get('/metrics').status_code == 200;"
        "heavy = [m for m in ('torch', 'transformers', 'sentence_transformers', 'faiss') if m in sys.modules];"
        "assert not heavy, f'Unexpected heavy imports: {heavy}';"
        "print('OK')"
    )
    res = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(backend_dir),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res.returncode == 0, f"STDOUT: {res.stdout}\nSTDERR: {res.stderr}"
    assert "OK" in res.stdout


def test_parameterized_route_label_and_in_progress_returns_to_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "METRICS_ENABLED", True)
    monkeypatch.setattr(settings, "METRICS_TOKEN", "")
    client = TestClient(app)

    resp = client.get("/prescriptions/660000000000000000000042?token=leak")
    assert resp.status_code == 401

    body = client.get("/metrics").text
    assert 'route="/prescriptions/{prescription_id}"' in body
    assert "660000000000000000000042" not in body
    assert "token=leak" not in body
    # In-progress gauge uses method-only label (never misleading route="__unmatched__")
    assert 'meditrack_http_requests_in_progress{method="GET"} 0.0' in body
    assert 'meditrack_http_requests_in_progress{method="GET",route=' not in body


def test_metrics_malformed_authorization_headers_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "METRICS_ENABLED", True)
    monkeypatch.setattr(settings, "METRICS_TOKEN", "expected-token")
    client = TestClient(app)

    for bad_header in ({}, {"Authorization": "Basic dXNlcjpwYXNz"}, {"Authorization": "Bearer "}, {"Authorization": "Bearer"}):
        resp = client.get("/metrics", headers=bad_header)
        assert resp.status_code == 401
        assert "expected-token" not in resp.text


@pytest.mark.asyncio
async def test_ai_metrics_groq_only_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "METRICS_ENABLED", True)
    monkeypatch.setattr(settings, "METRICS_TOKEN", "")
    monkeypatch.setattr(settings, "AI_PRIMARY_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "fake-groq-key")
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "")

    sample_before = metrics_mod._AI_REQUESTS_TOTAL.labels(
        provider="groq",
        model="llama-3.3-70b-versatile",
        fallback="false",
        outcome="success",
    )._value.get()

    with (
        patch.object(assistant_service, "call_groq_llm", new=AsyncMock(return_value="ok")),
        patch.object(assistant_service, "get_last_used_model", return_value="llama-3.3-70b-versatile"),
    ):
        text, provider, model, used_fallback = await assistant_service.call_llm_with_fallback("prompt")

    assert (text, provider, model, used_fallback) == ("ok", "groq", "llama-3.3-70b-versatile", False)
    sample_after = metrics_mod._AI_REQUESTS_TOTAL.labels(
        provider="groq",
        model="llama-3.3-70b-versatile",
        fallback="false",
        outcome="success",
    )._value.get()
    assert sample_after == sample_before + 1.0


@pytest.mark.asyncio
async def test_ai_metrics_both_providers_fail_preserves_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "METRICS_ENABLED", True)
    monkeypatch.setattr(settings, "AI_PRIMARY_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "fake-groq-key")
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "fake-openrouter-key")

    groq_err_before = metrics_mod._AI_REQUESTS_TOTAL.labels(
        provider="groq", model=settings.GROQ_MODEL, fallback="false", outcome="error"
    )._value.get()
    or_err_before = metrics_mod._AI_REQUESTS_TOTAL.labels(
        provider="openrouter", model=settings.OPENROUTER_MODEL, fallback="true", outcome="error"
    )._value.get()

    with (
        patch.object(assistant_service, "call_groq_llm", new=AsyncMock(side_effect=HTTPException(502, "groq failed"))),
        patch.object(assistant_service, "call_openrouter_llm", new=AsyncMock(side_effect=HTTPException(503, "openrouter failed"))),
    ):
        with pytest.raises(HTTPException) as exc_info:
            await assistant_service.call_llm_with_fallback("prompt")

    assert exc_info.value.status_code == 503
    assert exc_info.value.detail == "openrouter failed"
    assert metrics_mod._AI_REQUESTS_TOTAL.labels(
        provider="groq", model=settings.GROQ_MODEL, fallback="false", outcome="error"
    )._value.get() == groq_err_before + 1.0
    assert metrics_mod._AI_REQUESTS_TOTAL.labels(
        provider="openrouter", model=settings.OPENROUTER_MODEL, fallback="true", outcome="error"
    )._value.get() == or_err_before + 1.0


@pytest.mark.asyncio
async def test_ai_metrics_non_http_exception_from_primary_recorded_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "METRICS_ENABLED", True)
    monkeypatch.setattr(settings, "AI_PRIMARY_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "fake-groq-key")
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "fake-openrouter-key")

    err_before = metrics_mod._AI_REQUESTS_TOTAL.labels(
        provider="groq", model=settings.GROQ_MODEL, fallback="false", outcome="error"
    )._value.get()
    or_mock = AsyncMock()

    with (
        patch.object(assistant_service, "call_groq_llm", new=AsyncMock(side_effect=RuntimeError("unexpected boom"))),
        patch.object(assistant_service, "call_openrouter_llm", new=or_mock),
    ):
        with pytest.raises(RuntimeError, match="unexpected boom"):
            await assistant_service.call_llm_with_fallback("prompt")

    # Recorded exactly once and did NOT trigger fallback for non-HTTPException
    assert metrics_mod._AI_REQUESTS_TOTAL.labels(
        provider="groq", model=settings.GROQ_MODEL, fallback="false", outcome="error"
    )._value.get() == err_before + 1.0
    or_mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_ai_metrics_openrouter_primary_fallback_to_groq(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "METRICS_ENABLED", True)
    monkeypatch.setattr(settings, "AI_PRIMARY_PROVIDER", "openrouter")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "fake-groq-key")
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "fake-openrouter-key")

    or_err_before = metrics_mod._AI_REQUESTS_TOTAL.labels(
        provider="openrouter", model=settings.OPENROUTER_MODEL, fallback="false", outcome="error"
    )._value.get()
    groq_ok_before = metrics_mod._AI_REQUESTS_TOTAL.labels(
        provider="groq", model="llama-3.3-70b-versatile", fallback="true", outcome="success"
    )._value.get()

    with (
        patch.object(assistant_service, "call_openrouter_llm", new=AsyncMock(side_effect=HTTPException(429, "rate limited"))),
        patch.object(assistant_service, "call_groq_llm", new=AsyncMock(return_value="groq fallback ok")),
        patch.object(assistant_service, "get_last_used_model", return_value="llama-3.3-70b-versatile"),
    ):
        text, provider, model, used_fallback = await assistant_service.call_llm_with_fallback("prompt")

    assert (text, provider, model, used_fallback) == ("groq fallback ok", "groq", "llama-3.3-70b-versatile", True)
    assert metrics_mod._AI_REQUESTS_TOTAL.labels(
        provider="openrouter", model=settings.OPENROUTER_MODEL, fallback="false", outcome="error"
    )._value.get() == or_err_before + 1.0
    assert metrics_mod._AI_REQUESTS_TOTAL.labels(
        provider="groq", model="llama-3.3-70b-versatile", fallback="true", outcome="success"
    )._value.get() == groq_ok_before + 1.0
