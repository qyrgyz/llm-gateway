import logging
import time
from typing import Any

import httpx
from prometheus_client import Counter, Histogram

from app.providers import call_provider
from app.store import list_providers

logger = logging.getLogger(__name__)

FAILURE_THRESHOLD = 3
COOLDOWN_SECONDS = 30
DEFAULT_COST_PER_1K_TOKENS = 0.0005

REQUESTS_TOTAL = Counter(
    "llm_gateway_requests_total",
    "Total LLM gateway requests by team, provider, and status",
    ["team", "provider", "status"],
)
FALLBACKS_TOTAL = Counter(
    "llm_gateway_fallbacks_total",
    "Total LLM gateway fallbacks between providers",
    ["from_provider", "to_provider"],
)
LATENCY_SECONDS = Histogram(
    "llm_gateway_latency_seconds",
    "LLM gateway upstream request latency in seconds",
    ["provider"],
)
TOKENS_TOTAL = Counter(
    "llm_gateway_tokens_total",
    "Total LLM tokens consumed by team and provider",
    ["team", "provider"],
)

# In-memory per-provider circuit breaker state (per worker/process)
_circuits: dict[str, dict[str, Any]] = {}


def _get_circuit(provider: str) -> dict[str, Any]:
    if provider not in _circuits:
        _circuits[provider] = {
            "state": "CLOSED",
            "failures": 0,
            "open_until": None,
        }
    return _circuits[provider]


def _can_call(provider: str) -> bool:
    circuit = _get_circuit(provider)
    if circuit["state"] == "OPEN":
        open_until = circuit["open_until"]
        if open_until is not None and time.monotonic() >= open_until:
            circuit["state"] = "HALF_OPEN"
            logger.info("Circuit for %s transitioned OPEN -> HALF_OPEN (probe allowed)", provider)
            return True
        return False
    return True


def _record_success(provider: str) -> None:
    circuit = _get_circuit(provider)
    previous_state = circuit["state"]
    circuit["state"] = "CLOSED"
    circuit["failures"] = 0
    circuit["open_until"] = None
    if previous_state != "CLOSED":
        logger.info("Circuit for %s transitioned %s -> CLOSED", provider, previous_state)


def _record_failure(provider: str) -> None:
    circuit = _get_circuit(provider)
    previous_state = circuit["state"]
    circuit["failures"] += 1

    if previous_state == "HALF_OPEN" or circuit["failures"] >= FAILURE_THRESHOLD:
        circuit["state"] = "OPEN"
        circuit["open_until"] = time.monotonic() + COOLDOWN_SECONDS
        logger.warning(
            "Circuit for %s transitioned %s -> OPEN for %ds (consecutive failures: %d)",
            provider,
            previous_state,
            COOLDOWN_SECONDS,
            circuit["failures"],
        )


def _format_error(exc: Exception) -> str:
    if isinstance(exc, httpx.TimeoutException):
        return f"timeout ({exc})"
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        return f"HTTP {status} ({exc})"
    if isinstance(exc, httpx.TransportError):
        return f"transport error ({exc})"
    return f"{type(exc).__name__}: {exc}"


async def get_circuits_status() -> list[dict[str, Any]]:
    now = time.monotonic()
    providers = await list_providers()
    names: list[str] = [p["name"] for p in providers]
    for tracked in _circuits:
        if tracked not in names:
            names.append(tracked)

    statuses: list[dict[str, Any]] = []
    for name in names:
        circuit = _get_circuit(name)
        state = circuit["state"]
        open_until = circuit["open_until"]
        cooldown_remaining = 0.0
        if state == "OPEN" and open_until is not None:
            remaining = open_until - now
            if remaining <= 0:
                state = "HALF_OPEN"
                cooldown_remaining = 0.0
            else:
                cooldown_remaining = round(remaining, 1)
        statuses.append(
            {
                "name": name,
                "state": state,
                "consecutive_failures": circuit["failures"],
                "cooldown_remaining": cooldown_remaining,
            }
        )
    return statuses


def reset_circuit(provider: str) -> dict[str, Any]:
    circuit = _get_circuit(provider)
    circuit["state"] = "CLOSED"
    circuit["failures"] = 0
    circuit["open_until"] = None
    logger.info("Circuit for %s manually reset to CLOSED", provider)
    return {
        "name": provider,
        "state": "CLOSED",
        "consecutive_failures": 0,
        "cooldown_remaining": 0.0,
    }


async def route_request(messages: list[dict[str, Any]], team: str = "unknown") -> dict[str, Any]:
    fallback_from: str | None = None
    last_error: str | None = None

    provider_chain = await list_providers()
    for entry in provider_chain:
        provider = entry["name"]
        if not entry.get("enabled", True):
            logger.info("Skipping provider %s: disabled", provider)
            continue

        model = entry["model"]
        api_key = entry.get("api_key") or None
        cost_per_1k = entry.get("cost_per_1k_tokens", DEFAULT_COST_PER_1K_TOKENS)

        if not _can_call(provider):
            last_error = f"{provider}: circuit is OPEN"
            if fallback_from is None:
                fallback_from = provider
            REQUESTS_TOTAL.labels(team=team, provider=provider, status="circuit_open").inc()
            logger.warning("Skipping provider %s (%s): circuit is OPEN", provider, model)
            continue

        start = time.perf_counter()
        try:
            result = await call_provider(provider, model, messages, api_key=api_key)
            latency_seconds = time.perf_counter() - start
            latency_ms = round(latency_seconds * 1000, 2)
            _record_success(provider)

            LATENCY_SECONDS.labels(provider=provider).observe(latency_seconds)
            REQUESTS_TOTAL.labels(team=team, provider=provider, status="success").inc()
            TOKENS_TOTAL.labels(team=team, provider=provider).inc(result["tokens"])
            if fallback_from is not None:
                FALLBACKS_TOTAL.labels(from_provider=fallback_from, to_provider=provider).inc()

            estimated_cost_usd = round((result["tokens"] / 1000) * cost_per_1k, 6)
            return {
                **result,
                "fallback_from": fallback_from,
                "latency_ms": latency_ms,
                "estimated_cost_usd": estimated_cost_usd,
            }
        except (httpx.TimeoutException, httpx.HTTPStatusError, httpx.TransportError, Exception) as exc:
            latency_seconds = time.perf_counter() - start
            latency_ms = round(latency_seconds * 1000, 2)
            error_msg = _format_error(exc)
            last_error = f"{provider}: {error_msg}"
            if fallback_from is None:
                fallback_from = provider
            _record_failure(provider)

            LATENCY_SECONDS.labels(provider=provider).observe(latency_seconds)
            REQUESTS_TOTAL.labels(team=team, provider=provider, status="error").inc()

            logger.warning(
                "Provider %s (%s) failed after %.2fms: %s",
                provider,
                model,
                latency_ms,
                error_msg,
            )

    raise RuntimeError(f"All providers failed or were skipped. Last error: {last_error}")
