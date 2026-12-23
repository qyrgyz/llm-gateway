import secrets
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from app.config import ADMIN_PASSWORD
from app.router import get_circuits_status, reset_circuit
from app.store import (
    delete_virtual_key,
    list_providers,
    list_virtual_keys,
    update_provider,
    upsert_virtual_key,
)


def require_admin_auth(
    x_admin_password: str | None = Header(default=None, alias="X-Admin-Password"),
) -> None:
    if not ADMIN_PASSWORD:
        return
    if not x_admin_password or not secrets.compare_digest(x_admin_password, ADMIN_PASSWORD):
        raise HTTPException(status_code=401, detail="Invalid or missing admin password")


router = APIRouter(
    prefix="/api/admin",
    tags=["admin"],
    dependencies=[Depends(require_admin_auth)],
)


class VirtualKeyPayload(BaseModel):
    key: str = Field(min_length=1)
    team: str = Field(min_length=1)
    rpm_limit: int = Field(ge=1)


class ProviderUpdatePayload(BaseModel):
    model: str | None = None
    api_key: str | None = None
    enabled: bool | None = None
    cost_per_1k_tokens: float | None = Field(default=None, ge=0)


def _mask_api_key(api_key: str) -> str:
    if not api_key:
        return ""
    if len(api_key) <= 4:
        return "••••"
    return f"••••{api_key[-4:]}"


def _serialize_provider(provider: dict[str, Any]) -> dict[str, Any]:
    raw_key = provider.get("api_key", "")
    return {
        "name": provider["name"],
        "model": provider["model"],
        "api_key": _mask_api_key(raw_key),
        "has_api_key": bool(raw_key),
        "enabled": bool(provider.get("enabled", True)),
        "cost_per_1k_tokens": float(provider.get("cost_per_1k_tokens", 0.0005)),
    }


@router.get("/keys")
async def admin_list_keys() -> list[dict[str, Any]]:
    return await list_virtual_keys()


@router.post("/keys", status_code=201)
async def admin_upsert_key(payload: VirtualKeyPayload) -> dict[str, Any]:
    return await upsert_virtual_key(
        key=payload.key,
        team=payload.team,
        rpm_limit=payload.rpm_limit,
    )


@router.delete("/keys/{virtual_key}")
async def admin_delete_key(virtual_key: str) -> dict[str, Any]:
    deleted = await delete_virtual_key(virtual_key)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Virtual key '{virtual_key}' not found")
    return {"deleted": True, "key": virtual_key}


@router.get("/providers")
async def admin_list_providers() -> list[dict[str, Any]]:
    providers = await list_providers()
    return [_serialize_provider(p) for p in providers]


@router.put("/providers/{name}")
async def admin_update_provider(name: str, payload: ProviderUpdatePayload) -> dict[str, Any]:
    updated = await update_provider(
        name,
        model=payload.model,
        api_key=payload.api_key,
        enabled=payload.enabled,
        cost_per_1k_tokens=payload.cost_per_1k_tokens,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Provider '{name}' not found")
    return _serialize_provider(updated)


@router.get("/circuits")
async def admin_list_circuits() -> list[dict[str, Any]]:
    return await get_circuits_status()


@router.post("/circuits/{name}/reset")
async def admin_reset_circuit(name: str) -> dict[str, Any]:
    return reset_circuit(name)
