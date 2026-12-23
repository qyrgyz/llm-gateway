import time
import uuid

from fastapi import Depends, FastAPI, Header, HTTPException, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel

from app.config import VIRTUAL_KEYS
from app.rate_limiter import check_rate_limit
from app.router import route_request

app = FastAPI(title="llm-gateway")


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatCompletionRequest(BaseModel):
    model: str | None = None
    messages: list[ChatMessage]


def verify_virtual_key(authorization: str | None = Header(default=None)) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Authorization header")

    token = authorization.removeprefix("Bearer ").strip()
    if token not in VIRTUAL_KEYS:
        raise HTTPException(status_code=401, detail="Invalid virtual API key")

    return token


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/metrics")
async def metrics() -> Response:
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/v1/chat/completions")
async def chat_completions(
    request: ChatCompletionRequest,
    virtual_key: str = Depends(verify_virtual_key),
) -> dict:
    await check_rate_limit(virtual_key, VIRTUAL_KEYS[virtual_key])
    messages = [msg.model_dump() for msg in request.messages]
    team = virtual_key.removeprefix("sk-team-")

    try:
        result = await route_request(messages, team=team)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {
        "id": f"chatcmpl-{uuid.uuid4().hex}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": result["model"],
        "provider_used": result["provider"],
        "fallback_from": result["fallback_from"],
        "latency_ms": result["latency_ms"],
        "estimated_cost_usd": result["estimated_cost_usd"],
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": result["text"],
                },
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "total_tokens": result["tokens"],
        },
    }
