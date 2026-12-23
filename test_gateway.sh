#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${BASE_URL:-http://localhost:8000}"
PAYLOAD='{"messages":[{"role":"user","content":"Reply with OK."}]}'

echo "=== 1. Fallback & Circuit Breaker Demo (sk-team-alpha, 4 requests) ==="
for i in 1 2 3 4; do
  response=$(curl -sS -w "\n%{http_code}" -X POST "${BASE_URL}/v1/chat/completions" \
    -H "Authorization: Bearer sk-team-alpha" \
    -H "Content-Type: application/json" \
    -d "${PAYLOAD}")
  http_code=$(echo "${response}" | tail -n1)
  body=$(echo "${response}" | sed '$d')

  parsed=$(BODY="${body}" python3 -c '
import json, os
try:
    data = json.loads(os.environ["BODY"])
    provider = data.get("provider_used", "-")
    fallback = data.get("fallback_from", "-")
    print(f"provider_used={provider} fallback_from={fallback}")
except Exception:
    print(os.environ["BODY"])
')
  echo "Request ${i}: HTTP ${http_code} | ${parsed}"
done

echo ""
echo "=== 2. Rate Limit Demo (sk-team-beta, 3 RPM limit, 5 rapid requests) ==="
for i in 1 2 3 4 5; do
  http_code=$(curl -sS -o /dev/null -w "%{http_code}" -X POST "${BASE_URL}/v1/chat/completions" \
    -H "Authorization: Bearer sk-team-beta" \
    -H "Content-Type: application/json" \
    -d "${PAYLOAD}")
  echo "Request ${i}: HTTP ${http_code}"
done

echo ""
echo "=== 3. Prometheus Metrics Snapshot ==="
curl -sS "${BASE_URL}/metrics" | grep -E "^(llm_gateway_requests_total|llm_gateway_fallbacks_total|llm_gateway_tokens_total)" || true
