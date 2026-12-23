# llm-gateway

An OpenAI-compatible FastAPI LLM gateway with cross-provider fallback routing, per-provider circuit breaking, and Redis-backed per-team rate limiting.
Instrumented with Prometheus metrics and ready to run with Docker Compose alongside Redis, Prometheus, and Grafana.

## Architecture

```text
  Client
    │  POST /v1/chat/completions
    │  Authorization: Bearer <virtual_key>
    ▼
┌───────────────────────────────┐
│   FastAPI Gateway (:8000)     │
│   1. Virtual key auth         │
└──────────────┬────────────────┘
               ▼
┌───────────────────────────────┐
│   Redis Rate Limiter (:6379)  │  60s fixed window (rl:<key>:<window>)
│   429 if RPM exceeded         │
└──────────────┬────────────────┘
               ▼
┌───────────────────────────────┐
│  Circuit Breaker & Router     │  CLOSED → OPEN (3 fails / 30s) → HALF_OPEN
│  OpenAI ──► Gemini fallback   │
└──────────────┬────────────────┘
               │  GET /metrics (scraped every 5s)
               ▼
┌───────────────────────────────┐
│  Prometheus (:9090)           │
│       └──► Grafana (:3000)    │
└───────────────────────────────┘
```

## Quickstart

```bash
cp .env.example .env
# Edit .env with your API keys (OPENAI_API_KEY and/or GEMINI_API_KEY)
docker compose up --build -d
```

Verify the stack with:

```bash
chmod +x test_gateway.sh
./test_gateway.sh
```

Endpoints:
- Admin Dashboard: `http://localhost:8000` (optional `ADMIN_PASSWORD` can be set in `.env` to protect `/api/admin/*`)
- Gateway API: `http://localhost:8000` (`/health`, `/metrics`, `/v1/chat/completions`)
- Prometheus: `http://localhost:9090`
- Grafana: `http://localhost:3000` (default password: `admin`)

## Grafana Dashboard

![Grafana Dashboard](docs/grafana-dashboard.png)

## Prometheus Queries for Grafana

1. **Request rate by team, provider, and status**
   ```promql
   sum by (team, provider, status) (rate(llm_gateway_requests_total[1m]))
   ```
2. **Fallback rate between providers**
   ```promql
   sum by (from_provider, to_provider) (rate(llm_gateway_fallbacks_total[5m]))
   ```
3. **p95 upstream latency by provider (seconds)**
   ```promql
   histogram_quantile(0.95, sum by (le, provider) (rate(llm_gateway_latency_seconds_bucket[5m])))
   ```
4. **Total tokens consumed by team and provider**
   ```promql
   sum by (team, provider) (rate(llm_gateway_tokens_total[5m]))
   ```

## Known Trade-offs

- **In-memory circuit state vs. Redis:** Circuit breaker state (`CLOSED` / `OPEN` / `HALF_OPEN`) lives in a per-process Python dictionary. This avoids an extra Redis round-trip per provider attempt, but state resets on restart and is not shared across multiple workers or replicas.
- **Fixed-window RPM vs. token-bucket TPM:** The Redis limiter uses a 60-second fixed-window request counter (`rl:{virtual_key}:{window}` with a 65s TTL). It is simple and atomic, but allows short bursts at window boundaries and does not cap large-prompt token consumption.
- **Non-streaming vs. SSE streaming:** Responses are returned as a single JSON payload so token counts, cost estimates, and transparent fallbacks are straightforward to handle. Supporting `stream: true` SSE requires incremental proxying and deciding how to handle mid-stream failures.
