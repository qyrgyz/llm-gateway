import time

import redis.asyncio as redis
from fastapi import HTTPException

from app.config import REDIS_URL

WINDOW_SECONDS = 60
KEY_TTL_SECONDS = 65
SOCKET_TIMEOUT_SECONDS = 1.0

_client: redis.Redis | None = None


def get_redis_client() -> redis.Redis:
    global _client
    if _client is None:
        _client = redis.from_url(
            REDIS_URL,
            socket_connect_timeout=SOCKET_TIMEOUT_SECONDS,
            socket_timeout=SOCKET_TIMEOUT_SECONDS,
            decode_responses=True,
        )
    return _client


def _team_name(virtual_key: str) -> str:
    return virtual_key.removeprefix("sk-team-")


async def check_rate_limit(
    virtual_key: str,
    rpm_limit: int | None = None,
    team: str | None = None,
) -> None:
    if rpm_limit is None or team is None:
        from app.store import get_virtual_key

        record = await get_virtual_key(virtual_key)
        if record is None:
            raise HTTPException(status_code=401, detail="Invalid virtual API key")
        if rpm_limit is None:
            rpm_limit = int(record["rpm_limit"])
        if team is None:
            team = record.get("team") or _team_name(virtual_key)

    window = int(time.time()) // WINDOW_SECONDS
    redis_key = f"rl:{virtual_key}:{window}"
    client = get_redis_client()

    count = await client.incr(redis_key)
    if count == 1:
        await client.expire(redis_key, KEY_TTL_SECONDS)

    if count > rpm_limit:
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded ({count}/{rpm_limit} RPM) for team {team}",
        )
