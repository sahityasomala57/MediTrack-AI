"""Privacy-safe, optional Langfuse observability for MediTrack AI LLM & RAG calls.

Strict privacy guarantees:
- Never sends prompts, completions, OCR text, prescription contents, medicine names,
  patient details, health questions, emails, access tokens, or API keys.
- Automatic input/output capture is disabled (input/output are never passed, and a
  metadata-aware mask allows ONLY explicitly allowlisted metadata dicts and
  redacts everything else to "[REDACTED]").
- Missing credentials or Langfuse errors are strictly non-fatal and never break requests.
"""

import asyncio
import logging
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from app.config import settings

logger = logging.getLogger(__name__)

_SAFE_VALUE_RE = re.compile(r"[^A-Za-z0-9._:/-]")
_ALLOWED_EXTRA_METADATA_KEYS = frozenset({
    "rag_mode",
    "source_count",
    "has_personal_context",
    "language_code",
    "ocr_method",
})
_ALLOWED_METADATA_KEYS = _ALLOWED_EXTRA_METADATA_KEYS | frozenset({
    "operation",
    "provider",
    "fallback",
    "outcome",
    "error_category",
    "latency_ms",
})

_langfuse_client: Any = None
_init_attempted: bool = False


def _sanitize_scalar(value: Any, *, max_len: int = 80) -> Any:
    if isinstance(value, (bool, int, float)) or value is None:
        return value
    if isinstance(value, str):
        return _SAFE_VALUE_RE.sub("_", value.strip())[:max_len]
    return "[REDACTED]"


def _sanitize_model(model: str | None) -> str:
    if not model:
        return "unknown"
    cleaned = _SAFE_VALUE_RE.sub("_", str(model).strip())[:80]
    return cleaned or "unknown"


def _sanitize_extra_metadata(extra: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(extra, dict):
        return {}
    safe: dict[str, Any] = {}
    for key, value in extra.items():
        if key not in _ALLOWED_EXTRA_METADATA_KEYS:
            continue
        safe[key] = _sanitize_scalar(value, max_len=40)
    return safe


def _mask_payload(data: Any = None, **_kwargs: Any) -> Any:
    """Metadata-aware mask for Langfuse 5.x (invoked on input, output, and metadata).

    Allows only non-empty dicts whose keys are strictly a subset of
    `_ALLOWED_METADATA_KEYS` (with sanitized scalar values). Redacts all other
    payloads—including any accidental input/output or arbitrary metadata—to
    `"[REDACTED]"`.
    """
    if isinstance(data, dict) and data and set(data.keys()).issubset(_ALLOWED_METADATA_KEYS):
        return {k: _sanitize_scalar(v, max_len=80) for k, v in data.items()}
    return "[REDACTED]"


def extract_token_usage(source: Any) -> dict[str, int] | None:
    """Safely extract integer token usage from a Groq completion or OpenRouter usage dict."""
    if source is None:
        return None
    usage = getattr(source, "usage", None)
    if usage is None and isinstance(source, dict):
        usage = source.get("usage") if "usage" in source else source
    if usage is None:
        return None

    def _get_int(field_name: str) -> int | None:
        raw = usage.get(field_name) if isinstance(usage, dict) else getattr(usage, field_name, None)
        if isinstance(raw, bool) or raw is None:
            return None
        try:
            val = int(raw)
            return val if val >= 0 else None
        except (TypeError, ValueError):
            return None

    prompt_tokens = _get_int("prompt_tokens")
    completion_tokens = _get_int("completion_tokens")
    total_tokens = _get_int("total_tokens")
    result: dict[str, int] = {}
    if prompt_tokens is not None:
        result["input"] = prompt_tokens
    if completion_tokens is not None:
        result["output"] = completion_tokens
    if total_tokens is not None:
        result["total"] = total_tokens
    return result or None


def classify_error_category(exc: Exception) -> str:
    """Map an exception to a safe bounded error category without leaking messages."""
    status_code = getattr(exc, "status_code", None)
    if status_code in (401, 403):
        return "auth_error"
    if status_code == 429:
        return "rate_limited"
    if status_code in (400, 404):
        return "model_unavailable"
    if isinstance(status_code, int) and status_code >= 500:
        return "upstream_error"

    name = type(exc).__name__.lower()
    if isinstance(exc, TimeoutError) or "timeout" in name:
        return "timeout"
    if "authentication" in name or "permission" in name:
        return "auth_error"
    if "ratelimit" in name:
        return "rate_limited"
    if "connection" in name or "connect" in name:
        return "connection_error"
    if "jsondecode" in name or isinstance(exc, ValueError):
        return "invalid_response"
    return "unexpected_error"


def get_langfuse_client() -> Any:
    """Lazily initialize the Langfuse client; returns None when unconfigured or unavailable."""
    global _langfuse_client, _init_attempted
    if not settings.is_langfuse_configured:
        return None
    if _langfuse_client is not None:
        return _langfuse_client
    if _init_attempted:
        return None

    _init_attempted = True
    try:
        from langfuse import Langfuse

        _langfuse_client = Langfuse(
            public_key=settings.LANGFUSE_PUBLIC_KEY.strip(),
            secret_key=settings.LANGFUSE_SECRET_KEY.strip(),
            base_url=(settings.LANGFUSE_BASE_URL.strip() or "https://cloud.langfuse.com").rstrip("/"),
            environment=settings.ENVIRONMENT.strip() or "development",
            release=settings.APP_VERSION.strip() or "1.0.0",
            tracing_enabled=True,
            mask=_mask_payload,
        )
        return _langfuse_client
    except Exception as exc:
        logger.warning(
            "Langfuse initialization skipped (%s); continuing without LLM tracing.",
            type(exc).__name__,
        )
        _langfuse_client = None
        return None


def reset_langfuse_client() -> None:
    """Reset cached client state (for unit tests)."""
    global _langfuse_client, _init_attempted
    _langfuse_client = None
    _init_attempted = False


@dataclass
class ObservationState:
    """Mutable sanitized metadata holder finalized when an observation exits."""

    model: str | None = None
    outcome: str = "success"
    error_category: str | None = None
    usage_details: dict[str, int] | None = None
    source_count: int = 0
    extra_metadata: dict[str, Any] = field(default_factory=dict)


@contextmanager
def trace_llm_generation(
    *,
    operation: str,
    provider: str,
    model: str | None,
    fallback: bool,
    extra_metadata: dict[str, Any] | None = None,
) -> Iterator[ObservationState]:
    """Start a Langfuse generation observation before the LLM call and end in finally."""
    safe_operation = _SAFE_VALUE_RE.sub("_", str(operation or "llm_call"))[:60]
    safe_provider = provider if provider in ("groq", "openrouter") else "unknown"
    state = ObservationState(
        model=model,
        extra_metadata=dict(extra_metadata) if isinstance(extra_metadata, dict) else {},
    )

    obs: Any = None
    client = get_langfuse_client()
    if client is not None:
        try:
            obs = client.start_observation(
                name=safe_operation,
                as_type="generation",
                model=_sanitize_model(model),
                metadata={
                    "operation": safe_operation,
                    "provider": safe_provider,
                    "fallback": bool(fallback),
                    **_sanitize_extra_metadata(extra_metadata),
                },
            )
        except Exception as exc:
            logger.debug("Langfuse generation start skipped (%s).", type(exc).__name__)
            obs = None

    start = time.perf_counter()
    try:
        yield state
    except asyncio.CancelledError:
        state.outcome = "cancelled"
        state.error_category = "cancelled"
        raise
    finally:
        if obs is not None:
            try:
                latency_ms = round(max(0.0, time.perf_counter() - start) * 1000.0, 1)
                if state.outcome == "success":
                    safe_outcome = "success"
                    level = "DEFAULT"
                elif state.outcome == "cancelled":
                    safe_outcome = "cancelled"
                    level = "WARNING"
                else:
                    safe_outcome = "error"
                    level = "ERROR"
                final_meta: dict[str, Any] = {
                    "operation": safe_operation,
                    "provider": safe_provider,
                    "fallback": bool(fallback),
                    "outcome": safe_outcome,
                    "latency_ms": latency_ms,
                }
                if state.error_category:
                    final_meta["error_category"] = _SAFE_VALUE_RE.sub("_", str(state.error_category))[:40]
                final_meta.update(_sanitize_extra_metadata(state.extra_metadata))

                update_kwargs: dict[str, Any] = {
                    "model": _sanitize_model(state.model),
                    "metadata": final_meta,
                    "level": level,
                }
                if state.error_category and safe_outcome != "success":
                    update_kwargs["status_message"] = final_meta["error_category"]
                if state.usage_details:
                    update_kwargs["usage_details"] = state.usage_details

                obs.update(**update_kwargs)
            except Exception as exc:
                logger.debug("Langfuse generation update skipped (%s).", type(exc).__name__)
            finally:
                try:
                    obs.end()
                except Exception as exc:
                    logger.debug("Langfuse generation end skipped (%s).", type(exc).__name__)


@contextmanager
def trace_rag_retrieval(*, rag_mode: str) -> Iterator[ObservationState]:
    """Start a Langfuse retriever observation before RAG lookup and end in finally."""
    safe_mode = _SAFE_VALUE_RE.sub("_", str(rag_mode or "unknown"))[:20]
    state = ObservationState()

    obs: Any = None
    client = get_langfuse_client()
    if client is not None:
        try:
            obs = client.start_observation(
                name="rag_retrieval",
                as_type="retriever",
                metadata={"operation": "rag_retrieval", "rag_mode": safe_mode},
            )
        except Exception as exc:
            logger.debug("Langfuse retrieval start skipped (%s).", type(exc).__name__)
            obs = None

    start = time.perf_counter()
    try:
        yield state
    except asyncio.CancelledError:
        state.outcome = "cancelled"
        state.error_category = "cancelled"
        raise
    finally:
        if obs is not None:
            try:
                latency_ms = round(max(0.0, time.perf_counter() - start) * 1000.0, 1)
                if state.outcome == "success":
                    safe_outcome = "success"
                    level = "DEFAULT"
                elif state.outcome == "cancelled":
                    safe_outcome = "cancelled"
                    level = "WARNING"
                else:
                    safe_outcome = "error"
                    level = "ERROR"
                final_meta: dict[str, Any] = {
                    "operation": "rag_retrieval",
                    "rag_mode": safe_mode,
                    "source_count": max(0, int(state.source_count)),
                    "outcome": safe_outcome,
                    "latency_ms": latency_ms,
                }
                if state.error_category:
                    final_meta["error_category"] = _SAFE_VALUE_RE.sub("_", str(state.error_category))[:40]
                update_kwargs: dict[str, Any] = {
                    "metadata": final_meta,
                    "level": level,
                }
                if state.error_category and safe_outcome != "success":
                    update_kwargs["status_message"] = final_meta["error_category"]
                obs.update(**update_kwargs)
            except Exception as exc:
                logger.debug("Langfuse retrieval update skipped (%s).", type(exc).__name__)
            finally:
                try:
                    obs.end()
                except Exception as exc:
                    logger.debug("Langfuse retrieval end skipped (%s).", type(exc).__name__)


def record_llm_generation(
    *,
    operation: str,
    provider: str,
    model: str | None,
    fallback: bool,
    outcome: str,
    duration_seconds: float,
    usage_details: dict[str, int] | None = None,
    error_category: str | None = None,
    extra_metadata: dict[str, Any] | None = None,
) -> None:
    """Backward-compatible helper emitting a metadata-only Langfuse generation observation."""
    with trace_llm_generation(
        operation=operation,
        provider=provider,
        model=model,
        fallback=fallback,
        extra_metadata=extra_metadata,
    ) as obs_state:
        obs_state.outcome = outcome
        obs_state.error_category = error_category
        obs_state.usage_details = usage_details


def record_rag_retrieval(
    *,
    rag_mode: str,
    source_count: int,
    duration_seconds: float,
    outcome: str = "success",
    error_category: str | None = None,
) -> None:
    """Backward-compatible helper emitting a metadata-only Langfuse retriever observation."""
    with trace_rag_retrieval(rag_mode=rag_mode) as obs_state:
        obs_state.source_count = source_count
        obs_state.outcome = outcome
        obs_state.error_category = error_category


def shutdown_langfuse() -> None:
    """Flush and shut down Langfuse cleanly on app shutdown (never raises)."""
    global _langfuse_client
    if _langfuse_client is None:
        return
    try:
        _langfuse_client.flush()
        _langfuse_client.shutdown()
    except Exception as exc:
        logger.debug("Langfuse shutdown skipped (%s).", type(exc).__name__)
    finally:
        _langfuse_client = None
