# Langfuse Observability (Privacy-Safe, Optional)

MediTrack AI integrates the `langfuse` Python SDK (`>=5.0.0`) strictly for **metadata-only** tracing of LLM and RAG operations.

## Environment Variables

| Variable | Default | Description |
| --- | --- | --- |
| `LANGFUSE_PUBLIC_KEY` | `""` | Langfuse project public key (`pk-lf-...`). |
| `LANGFUSE_SECRET_KEY` | `""` | Langfuse project secret key (`sk-lf-...`, backend-only secret). |
| `LANGFUSE_BASE_URL` | `https://cloud.langfuse.com` | Langfuse Cloud or self-hosted base URL. |

If either key is empty, Langfuse initializes as a no-op and Groq/OpenRouter continue working normally.

## What Is Recorded

- `operation` (`assistant_chat`, `assistant_greeting`, `prescription_structuring`, `rag_retrieval`)
- `provider` (`groq` or `openrouter`) and sanitized `model`
- `fallback` (`true` / `false`)
- `latency_ms`
- `outcome` (`success` / `error`) and bounded `error_category` (`auth_error`, `rate_limited`, `timeout`, `connection_error`, `model_unavailable`, `upstream_error`, `invalid_response`, `unexpected_error`)
- `usage_details` (`input`, `output`, `total` tokens when returned by the provider)
- Allowlisted context flags (`rag_mode`, `source_count`, `has_personal_context`, `language_code`)

## Privacy Guarantees

- Automatic input/output capture is disabled: `input` and `output` are **never** passed to Langfuse observations, and a metadata-aware `mask` callback allows only explicitly allowlisted metadata dicts while redacting everything else to `"[REDACTED]"`.
- Observations start **before** each LLM/RAG call and end in `finally` so Langfuse native span durations match actual operation latency.
- Concurrent FastAPI requests are isolated via `contextvars.ContextVar` so model names, providers, and token usage cannot bleed across requests.
- Prescription text, OCR output, medicine names, patient details, health questions, prompts, completions, emails, access tokens, and API keys are never sent.
- All Langfuse initialization, emission, and shutdown errors are caught and never affect user requests.

## Render Deployment

1. Create a free project in Langfuse Cloud (`cloud.langfuse.com`).
2. Add `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, and `LANGFUSE_BASE_URL` in Render → Environment.
3. Redeploy. No extra services or containers are needed on Render.
