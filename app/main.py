from contextlib import asynccontextmanager
import logging
from pathlib import Path
import time
import uuid

from fastapi import Depends, FastAPI, Header, HTTPException, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel

from app.admin import router as admin_router
from app.rate_limiter import check_rate_limit
from app.router import route_request
from app.store import get_virtual_key, seed_defaults

logger = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        await seed_defaults()
    except Exception as exc:
        logger.warning("Could not seed defaults into Redis on startup: %s", exc)
    yield


app = FastAPI(title="llm-gateway", lifespan=lifespan)
app.include_router(admin_router)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatCompletionRequest(BaseModel):
    model: str | None = None
    messages: list[ChatMessage]


async def verify_virtual_key(authorization: str | None = Header(default=None)) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Authorization header")

    token = authorization.removeprefix("Bearer ").strip()
    record = await get_virtual_key(token)
    if record is None:
        raise HTTPException(status_code=401, detail="Invalid virtual API key")

    return record


@app.get("/")
async def admin_ui() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/metrics")
async def metrics() -> Response:
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/v1/chat/completions")
async def chat_completions(
    request: ChatCompletionRequest,
    key_record: dict = Depends(verify_virtual_key),
) -> dict:
    virtual_key = key_record["key"]
    team = key_record["team"]
    rpm_limit = int(key_record["rpm_limit"])

    await check_rate_limit(virtual_key, rpm_limit=rpm_limit, team=team)
    messages = [msg.model_dump() for msg in request.messages]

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
