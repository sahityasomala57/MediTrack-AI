"""Tests for optional, privacy-safe Langfuse observability (including real SDK export)."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from langfuse import Langfuse
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.config import settings
from app.main import app
from app.middleware import metrics as metrics_mod
from app.services import assistant_service, langfuse_service, ocr_service


@pytest.fixture(autouse=True)
def _reset_lf() -> None:
    langfuse_service.reset_langfuse_client()
    yield
    langfuse_service.reset_langfuse_client()


def test_missing_credentials_disables_langfuse_without_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "LANGFUSE_PUBLIC_KEY", "")
    monkeypatch.setattr(settings, "LANGFUSE_SECRET_KEY", "")
    assert langfuse_service.get_langfuse_client() is None

    with langfuse_service.trace_llm_generation(
        operation="assistant_chat",
        provider="groq",
        model="llama-3.3-70b-versatile",
        fallback=False,
    ) as obs_state:
        obs_state.outcome = "success"
    with langfuse_service.trace_rag_retrieval(rag_mode="lexical") as rag_state:
        rag_state.source_count = 2


def test_metadata_aware_mask_allows_only_safe_metadata_and_redacts_everything_else() -> None:
    # Allowed metadata dict survives intact (with string sanitization)
    allowed = {
        "operation": "assistant_chat",
        "provider": "groq",
        "fallback": False,
        "outcome": "success",
        "latency_ms": 123.4,
        "rag_mode": "lexical",
        "source_count": 2,
        "has_personal_context": True,
        "language_code": "en",
    }
    assert langfuse_service._mask_payload(data=allowed) == allowed

    # Any non-allowlisted key or arbitrary payload is completely redacted
    assert langfuse_service._mask_payload(data={"prompt": "Patient Alice takes Metformin"}) == "[REDACTED]"
    assert langfuse_service._mask_payload(data={**allowed, "medicine_name": "Metformin"}) == "[REDACTED]"
    assert langfuse_service._mask_payload(data="raw prescription text") == "[REDACTED]"
    assert langfuse_service._mask_payload(data=["item1", "item2"]) == "[REDACTED]"
    assert langfuse_service._mask_payload(data={}) == "[REDACTED]"

    safe = langfuse_service._sanitize_extra_metadata({
        "rag_mode": "lexical",
        "source_count": 3,
        "has_personal_context": True,
        "language_code": "en",
        "prompt": "Patient Alice takes Metformin 500mg",
        "medicine_name": "Metformin",
        "email": "alice@example.com",
        "api_key": "gsk_secret",
        "ocr_text": "Rx Amoxicillin",
    })
    assert safe == {
        "rag_mode": "lexical",
        "source_count": 3,
        "has_personal_context": True,
        "language_code": "en",
    }


def test_extract_token_usage_from_groq_and_openrouter() -> None:
    groq_completion = SimpleNamespace(
        usage=SimpleNamespace(prompt_tokens=120, completion_tokens=45, total_tokens=165)
    )
    assert langfuse_service.extract_token_usage(groq_completion) == {
        "input": 120,
        "output": 45,
        "total": 165,
    }
    or_payload = {"usage": {"prompt_tokens": 50, "completion_tokens": 20, "total_tokens": 70}}
    assert langfuse_service.extract_token_usage(or_payload) == {
        "input": 50,
        "output": 20,
        "total": 70,
    }
    assert langfuse_service.extract_token_usage({}) is None


def _make_in_memory_langfuse() -> tuple[Langfuse, InMemorySpanExporter]:
    """Create a fresh isolated Langfuse 5.x instance backed by an InMemorySpanExporter."""
    exporter = InMemorySpanExporter()
    pk = f"pk-lf-test-{uuid4().hex}"
    lf = Langfuse(
        public_key=pk,
        secret_key="sk-lf-test",
        base_url="https://cloud.langfuse.com",
        environment="production",
        release="1.0.0",
        tracing_enabled=True,
        mask=langfuse_service._mask_payload,
        span_exporter=exporter,
    )
    langfuse_service._langfuse_client = lf
    langfuse_service._init_attempted = True
    return lf, exporter


@pytest.mark.asyncio
async def test_real_langfuse_sdk_exports_safe_metadata_usage_and_real_duration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "LANGFUSE_PUBLIC_KEY", "pk-lf-test")
    monkeypatch.setattr(settings, "LANGFUSE_SECRET_KEY", "sk-lf-test")
    monkeypatch.setattr(settings, "AI_PRIMARY_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "fake-groq-key")
    monkeypatch.setattr(settings, "METRICS_ENABLED", True)

    lf, exporter = _make_in_memory_langfuse()

    before_prom = metrics_mod._AI_REQUESTS_TOTAL.labels(
        provider="groq", model="llama-3.3-70b-versatile", fallback="false", outcome="success"
    )._value.get()

    async def _fake_groq(_prompt: str) -> str:
        await asyncio.sleep(0.06)
        assistant_service._LAST_USED_MODEL_VAR.set("llama-3.3-70b-versatile")
        assistant_service._LAST_USED_PROVIDER_VAR.set("groq")
        assistant_service._LAST_TOKEN_USAGE_VAR.set({"input": 80, "output": 25, "total": 105})
        return "Sensitive educational answer mentioning Metformin"

    secret_prompt = "Patient Bob (bob@example.com) takes Metformin 500mg Rx-42"
    try:
        with patch.object(assistant_service, "call_groq_llm", new=_fake_groq):
            text, provider, model, fallback = await assistant_service.call_llm_with_fallback(
                secret_prompt,
                operation="assistant_chat",
                extra_metadata={"rag_mode": "lexical", "source_count": 2, "medicine_name": "Metformin"},
            )
        lf.flush()
        spans = exporter.get_finished_spans()
    finally:
        lf.shutdown()

    assert (text, provider, model, fallback) == (
        "Sensitive educational answer mentioning Metformin",
        "groq",
        "llama-3.3-70b-versatile",
        False,
    )
    assert len(spans) == 1
    span = spans[0]
    attrs = dict(span.attributes or {})

    # Safe metadata MUST survive Langfuse 5.x masking
    assert attrs.get("langfuse.observation.type") == "generation"
    assert attrs.get("langfuse.observation.model.name") == "llama-3.3-70b-versatile"
    assert attrs.get("langfuse.observation.metadata.operation") == '"assistant_chat"'
    assert attrs.get("langfuse.observation.metadata.provider") == '"groq"'
    assert attrs.get("langfuse.observation.metadata.outcome") == '"success"'
    assert attrs.get("langfuse.observation.metadata.fallback") == "false"
    assert attrs.get("langfuse.observation.metadata.rag_mode") == '"lexical"'
    assert attrs.get("langfuse.observation.metadata.source_count") == "2"
    assert "langfuse.observation.metadata.latency_ms" in attrs
    assert attrs.get("langfuse.observation.usage_details") == '{"input": 80, "output": 25, "total": 105}'

    # Native OTEL span duration must reflect the real async sleep (>= 40ms)
    span_duration_ms = (span.end_time - span.start_time) / 1_000_000.0
    assert span_duration_ms >= 40.0

    # Zero sensitive data anywhere in exported span attributes
    serialized = str(attrs)
    for forbidden in ("Bob", "bob@example.com", "Metformin", "Rx-42", "fake-groq-key", "sk-lf-test", "Sensitive educational"):
        assert forbidden not in serialized

    # Prometheus counter still updated
    after_prom = metrics_mod._AI_REQUESTS_TOTAL.labels(
        provider="groq", model="llama-3.3-70b-versatile", fallback="false", outcome="success"
    )._value.get()
    assert after_prom == before_prom + 1.0


@pytest.mark.asyncio
async def test_concurrent_llm_requests_do_not_mix_model_usage_or_spans(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "LANGFUSE_PUBLIC_KEY", "pk-lf-test")
    monkeypatch.setattr(settings, "LANGFUSE_SECRET_KEY", "sk-lf-test")
    monkeypatch.setattr(settings, "AI_PRIMARY_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "fake-groq-key")
    monkeypatch.setattr(settings, "METRICS_ENABLED", True)

    lf, exporter = _make_in_memory_langfuse()

    async def _overlapping_groq(prompt: str) -> str:
        if prompt == "req-slow":
            await asyncio.sleep(0.08)
            assistant_service._LAST_USED_MODEL_VAR.set("model-slow")
            assistant_service._LAST_USED_PROVIDER_VAR.set("groq")
            assistant_service._LAST_TOKEN_USAGE_VAR.set({"input": 111, "output": 11, "total": 122})
            return "answer-slow"
        await asyncio.sleep(0.01)
        assistant_service._LAST_USED_MODEL_VAR.set("model-fast")
        assistant_service._LAST_USED_PROVIDER_VAR.set("groq")
        assistant_service._LAST_TOKEN_USAGE_VAR.set({"input": 222, "output": 22, "total": 244})
        return "answer-fast"

    try:
        with patch.object(assistant_service, "call_groq_llm", new=_overlapping_groq):
            res_slow, res_fast = await asyncio.gather(
                assistant_service.call_llm_with_fallback("req-slow", operation="op_slow"),
                assistant_service.call_llm_with_fallback("req-fast", operation="op_fast"),
            )
        lf.flush()
        spans = exporter.get_finished_spans()
    finally:
        lf.shutdown()

    assert res_slow == ("answer-slow", "groq", "model-slow", False)
    assert res_fast == ("answer-fast", "groq", "model-fast", False)
    assert len(spans) == 2

    by_op = {dict(s.attributes or {}).get("langfuse.observation.metadata.operation"): dict(s.attributes or {}) for s in spans}
    assert by_op['"op_slow"']["langfuse.observation.model.name"] == "model-slow"
    assert by_op['"op_slow"']["langfuse.observation.usage_details"] == '{"input": 111, "output": 11, "total": 122}'
    assert by_op['"op_fast"']["langfuse.observation.model.name"] == "model-fast"
    assert by_op['"op_fast"']["langfuse.observation.usage_details"] == '{"input": 222, "output": 22, "total": 244}'


@pytest.mark.asyncio
async def test_failed_groq_call_records_safe_error_category_and_preserves_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "LANGFUSE_PUBLIC_KEY", "pk-lf-test")
    monkeypatch.setattr(settings, "LANGFUSE_SECRET_KEY", "sk-lf-test")
    monkeypatch.setattr(settings, "AI_PRIMARY_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "fake-groq-key")
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "")

    lf, exporter = _make_in_memory_langfuse()

    try:
        with patch.object(
            assistant_service,
            "call_groq_llm",
            new=AsyncMock(side_effect=HTTPException(status_code=429, detail="secret prompt leaked here")),
        ):
            with pytest.raises(HTTPException) as exc_info:
                await assistant_service.call_llm_with_fallback("Patient secret question")
        lf.flush()
        spans = exporter.get_finished_spans()
    finally:
        lf.shutdown()

    assert exc_info.value.status_code == 429
    assert len(spans) == 1
    attrs = dict(spans[0].attributes or {})
    assert attrs.get("langfuse.observation.level") == "ERROR"
    assert attrs.get("langfuse.observation.metadata.outcome") == '"error"'
    assert attrs.get("langfuse.observation.metadata.error_category") == '"rate_limited"'
    assert "secret prompt leaked here" not in str(attrs)
    assert "Patient secret question" not in str(attrs)


@pytest.mark.asyncio
async def test_langfuse_failure_never_breaks_user_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "LANGFUSE_PUBLIC_KEY", "pk-lf-test")
    monkeypatch.setattr(settings, "LANGFUSE_SECRET_KEY", "sk-lf-test")
    monkeypatch.setattr(settings, "AI_PRIMARY_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "fake-groq-key")

    fake_client = MagicMock()
    fake_client.start_observation = MagicMock(side_effect=RuntimeError("langfuse down"))
    langfuse_service._langfuse_client = fake_client

    with patch.object(assistant_service, "call_groq_llm", new=AsyncMock(return_value="groq still works")):
        text, provider, _, _ = await assistant_service.call_llm_with_fallback("hello")

    assert text == "groq still works"
    assert provider == "groq"


@pytest.mark.asyncio
async def test_rag_retrieval_traces_counts_without_user_question(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "LANGFUSE_PUBLIC_KEY", "pk-lf-test")
    monkeypatch.setattr(settings, "LANGFUSE_SECRET_KEY", "sk-lf-test")
    monkeypatch.setattr(settings, "RAG_MODE", "lexical")

    lf, exporter = _make_in_memory_langfuse()

    try:
        with patch.object(
            assistant_service,
            "retrieve_relevant_sources_lexical",
            new=AsyncMock(return_value=([MagicMock()], {"c1": "chunk"})),
        ):
            await assistant_service.retrieve_relevant_sources("Can I take Warfarin with Aspirin?")
        lf.flush()
        spans = exporter.get_finished_spans()
    finally:
        lf.shutdown()

    assert len(spans) == 1
    attrs = dict(spans[0].attributes or {})
    assert attrs.get("langfuse.observation.type") == "retriever"
    assert attrs.get("langfuse.observation.metadata.rag_mode") == '"lexical"'
    assert attrs.get("langfuse.observation.metadata.source_count") == "1"
    assert "Warfarin" not in str(attrs)
    assert "Aspirin" not in str(attrs)


@pytest.mark.asyncio
async def test_ocr_groq_structuring_traces_without_ocr_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "LANGFUSE_PUBLIC_KEY", "pk-lf-test")
    monkeypatch.setattr(settings, "LANGFUSE_SECRET_KEY", "sk-lf-test")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "fake-groq-key")

    lf, exporter = _make_in_memory_langfuse()

    fake_completion = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content='{"medicines": []}'))],
        usage=SimpleNamespace(prompt_tokens=200, completion_tokens=30, total_tokens=230),
    )
    fake_groq_instance = MagicMock()
    fake_groq_instance.chat.completions.create = AsyncMock(return_value=fake_completion)

    try:
        with patch("groq.AsyncGroq", return_value=fake_groq_instance):
            parsed = await ocr_service._call_groq_structuring("Tab. Amoxicillin 500mg Patient Alice")
        lf.flush()
        spans = exporter.get_finished_spans()
    finally:
        lf.shutdown()

    assert parsed == {"medicines": []}
    assert len(spans) == 1
    attrs = dict(spans[0].attributes or {})
    assert attrs.get("langfuse.observation.type") == "generation"
    assert attrs.get("langfuse.observation.metadata.operation") == '"prescription_structuring"'
    assert attrs.get("langfuse.observation.usage_details") == '{"input": 200, "output": 30, "total": 230}'
    assert "Amoxicillin" not in str(attrs)
    assert "Alice" not in str(attrs)


def test_metrics_endpoint_still_healthy_with_langfuse_present() -> None:
    client = TestClient(app)
    assert client.get("/health").status_code == 200
    assert client.get("/metrics").status_code == 200


@pytest.mark.asyncio
async def test_cancelled_llm_call_records_cancelled_outcome_and_reraises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "LANGFUSE_PUBLIC_KEY", "pk-lf-test")
    monkeypatch.setattr(settings, "LANGFUSE_SECRET_KEY", "sk-lf-test")
    monkeypatch.setattr(settings, "AI_PRIMARY_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "fake-groq-key")

    lf, exporter = _make_in_memory_langfuse()

    async def _hang(_prompt: str) -> str:
        await asyncio.sleep(10)
        return "never"

    try:
        with patch.object(assistant_service, "call_groq_llm", new=_hang):
            task = asyncio.create_task(
                assistant_service.call_llm_with_fallback("Patient cancel test", operation="op_cancel")
            )
            await asyncio.sleep(0.05)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        lf.flush()
        spans = exporter.get_finished_spans()
    finally:
        lf.shutdown()

    assert len(spans) == 1
    attrs = dict(spans[0].attributes or {})
    assert attrs.get("langfuse.observation.metadata.outcome") == '"cancelled"'
    assert attrs.get("langfuse.observation.metadata.error_category") == '"cancelled"'
    assert attrs.get("langfuse.observation.level") == "WARNING"
    assert "Patient cancel test" not in str(attrs)
