# Prometheus Metrics

MediTrack AI exposes a lightweight, privacy-safe Prometheus scrape endpoint at `GET /metrics` powered by `prometheus-client` (no embedded Prometheus server or Grafana in the backend container).

## Environment Variables

| Variable | Default | Description |
| --- | --- | --- |
| `METRICS_ENABLED` | `true` | Enables HTTP/AI metric recording and the `GET /metrics` endpoint. Returns `404` when `false`. |
| `METRICS_TOKEN` | `""` | Optional bearer token. When set, `GET /metrics` requires `Authorization: Bearer <METRICS_TOKEN>` (constant-time check; never logged). |

Health endpoints (`/health`, `/health/database`, `/health/ready`) never depend on metrics availability.

## Exported Metrics

- `meditrack_http_requests_total{method, route, status_code}` — Counter of handled HTTP requests (excludes `/metrics`).
- `meditrack_http_request_duration_seconds{method, route}` — Histogram of HTTP request latency.
- `meditrack_http_requests_in_progress{method}` — Gauge of in-flight HTTP requests (method-only label because the route template is not matched yet when entering middleware).
- `meditrack_ai_requests_total{provider, model, fallback, outcome}` — Counter of LLM calls (`provider` in `groq`/`openrouter`/`unknown`, `fallback` in `true`/`false`, `outcome` in `success`/`error`).
- `meditrack_ai_request_duration_seconds{provider, model, fallback, outcome}` — Histogram of LLM latency.

## Privacy & Cardinality Safeguards

- Route labels use matched FastAPI route templates (e.g., `/prescriptions/{prescription_id}`) or `__unmatched__` for unmatched paths — never raw URLs, IDs, query parameters, user IDs, or emails.
- AI metrics never record prompts, responses, prescription text, medicine names, patient info, or API keys.

## External Prometheus Scrape Example

```yaml
scrape_configs:
  - job_name: meditrack-api
    scheme: https
    metrics_path: /metrics
    scrape_interval: 30s
    authorization:
      type: Bearer
      credentials: "<METRICS_TOKEN>"
    static_configs:
      - targets: ["<your-render-service>.onrender.com"]
```
