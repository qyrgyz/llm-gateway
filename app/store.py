import json
import logging
from typing import Any

from app.config import PROVIDER_CHAIN, VIRTUAL_KEYS
from app.rate_limiter import get_redis_client

logger = logging.getLogger(__name__)

VIRTUAL_KEYS_HASH = "gw:config:virtual_keys"
PROVIDERS_HASH = "gw:config:providers"
PROVIDER_ORDER_KEY = "gw:config:provider_order"


def _derive_team(virtual_key: str) -> str:
    return virtual_key.removeprefix("sk-team-")


async def seed_defaults() -> None:
    """Seed Redis from app/config.py if dynamic config keys do not exist yet."""
    client = get_redis_client()

    if not await client.exists(VIRTUAL_KEYS_HASH):
        mapping: dict[str, str] = {}
        for key, rpm_limit in VIRTUAL_KEYS.items():
            mapping[key] = json.dumps(
                {
                    "key": key,
                    "team": _derive_team(key),
                    "rpm_limit": int(rpm_limit),
                }
            )
        if mapping:
            await client.hset(VIRTUAL_KEYS_HASH, mapping=mapping)
            logger.info("Seeded %d default virtual keys into Redis", len(mapping))

    if not await client.exists(PROVIDERS_HASH):
        mapping = {}
        order: list[str] = []
        for entry in PROVIDER_CHAIN:
            name = entry["name"]
            order.append(name)
            mapping[name] = json.dumps(
                {
                    "name": name,
                    "model": entry["model"],
                    "api_key": entry.get("api_key", ""),
                    "enabled": bool(entry.get("enabled", True)),
                    "cost_per_1k_tokens": float(entry.get("cost_per_1k_tokens", 0.0005)),
                }
            )
        if mapping:
            await client.hset(PROVIDERS_HASH, mapping=mapping)
            await client.set(PROVIDER_ORDER_KEY, json.dumps(order))
            logger.info("Seeded %d default providers into Redis", len(mapping))


async def list_virtual_keys() -> list[dict[str, Any]]:
    client = get_redis_client()
    raw_items = await client.hgetall(VIRTUAL_KEYS_HASH)
    items = [json.loads(val) for val in raw_items.values()]
    items.sort(key=lambda item: (item.get("team", ""), item.get("key", "")))
    return items


async def get_virtual_key(key: str) -> dict[str, Any] | None:
    client = get_redis_client()
    raw = await client.hget(VIRTUAL_KEYS_HASH, key)
    if raw is None:
        return None
    return json.loads(raw)


async def upsert_virtual_key(key: str, team: str, rpm_limit: int) -> dict[str, Any]:
    record = {
        "key": key.strip(),
        "team": team.strip(),
        "rpm_limit": int(rpm_limit),
    }
    client = get_redis_client()
    await client.hset(VIRTUAL_KEYS_HASH, record["key"], json.dumps(record))
    return record


async def delete_virtual_key(key: str) -> bool:
    client = get_redis_client()
    removed = await client.hdel(VIRTUAL_KEYS_HASH, key)
    return bool(removed)


async def list_providers() -> list[dict[str, Any]]:
    client = get_redis_client()
    raw_items = await client.hgetall(PROVIDERS_HASH)
    raw_order = await client.get(PROVIDER_ORDER_KEY)
    order: list[str] = json.loads(raw_order) if raw_order else []

    providers_by_name = {name: json.loads(val) for name, val in raw_items.items()}
    ordered: list[dict[str, Any]] = []
    seen: set[str] = set()

    for name in order:
        if name in providers_by_name:
            ordered.append(providers_by_name[name])
            seen.add(name)

    for name in sorted(providers_by_name):
        if name not in seen:
            ordered.append(providers_by_name[name])

    return ordered


async def get_provider(name: str) -> dict[str, Any] | None:
    client = get_redis_client()
    raw = await client.hget(PROVIDERS_HASH, name)
    if raw is None:
        return None
    return json.loads(raw)


async def update_provider(
    name: str,
    *,
    model: str | None = None,
    api_key: str | None = None,
    enabled: bool | None = None,
    cost_per_1k_tokens: float | None = None,
) -> dict[str, Any] | None:
    client = get_redis_client()
    existing = await get_provider(name)
    if existing is None:
        return None

    if model is not None:
        existing["model"] = model.strip()
    if api_key is not None and api_key.strip() and "•" not in api_key and "****" not in api_key:
        existing["api_key"] = api_key.strip()
    if enabled is not None:
        existing["enabled"] = bool(enabled)
    if cost_per_1k_tokens is not None:
        existing["cost_per_1k_tokens"] = float(cost_per_1k_tokens)

    await client.hset(PROVIDERS_HASH, name, json.dumps(existing))
    return existing
