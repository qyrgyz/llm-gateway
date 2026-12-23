from typing import Any
import httpx

from app.config import GEMINI_API_KEY, NVIDIA_API_KEY, OPENAI_API_KEY

OPENAI_API_URL = "https://api.openai.com/v1/chat/completions"
NVIDIA_API_URL = "https://integrate.api.nvidia.com/v1/chat/completions"
GEMINI_API_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"


def _to_gemini_payload(messages: list[dict[str, Any]]) -> dict[str, Any]:
    contents: list[dict[str, Any]] = []
    system_parts: list[dict[str, str]] = []

    for msg in messages:
        role = msg.get("role", "user")
        content = msg.get("content", "")
        if role == "system":
            system_parts.append({"text": content})
        else:
            gemini_role = "model" if role == "assistant" else "user"
            contents.append({"role": gemini_role, "parts": [{"text": content}]})

    payload: dict[str, Any] = {"contents": contents}
    if system_parts:
        payload["systemInstruction"] = {"parts": system_parts}
    return payload


async def _call_openai_compatible(
    url: str,
    api_key: str,
    key_env_name: str,
    provider: str,
    messages: list[dict[str, Any]],
    model: str,
) -> dict[str, Any]:
    if not api_key:
        raise ValueError(f"{key_env_name} is not configured")

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "messages": messages,
    }

    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.post(url, headers=headers, json=payload)
        response.raise_for_status()
        data = response.json()

    text = data["choices"][0]["message"]["content"]
    tokens = data.get("usage", {}).get("total_tokens", 0)
    used_model = data.get("model", model)

    return {
        "text": text,
        "tokens": tokens,
        "model": used_model,
        "provider": provider,
    }


async def call_openai(
    messages: list[dict[str, Any]],
    model: str = "gpt-4o-mini",
    api_key: str | None = None,
) -> dict[str, Any]:
    return await _call_openai_compatible(
        url=OPENAI_API_URL,
        api_key=OPENAI_API_KEY if api_key is None else api_key,
        key_env_name="OPENAI_API_KEY",
        provider="openai",
        messages=messages,
        model=model,
    )


async def call_nvidia(
    messages: list[dict[str, Any]],
    model: str = "meta/llama-3.1-8b-instruct",
    api_key: str | None = None,
) -> dict[str, Any]:
    return await _call_openai_compatible(
        url=NVIDIA_API_URL,
        api_key=NVIDIA_API_KEY if api_key is None else api_key,
        key_env_name="NVIDIA_API_KEY",
        provider="nvidia",
        messages=messages,
        model=model,
    )


async def call_gemini(
    messages: list[dict[str, Any]],
    model: str = "gemini-2.0-flash",
    api_key: str | None = None,
) -> dict[str, Any]:
    resolved_key = GEMINI_API_KEY if api_key is None else api_key
    if not resolved_key:
        raise ValueError("GEMINI_API_KEY is not configured")

    url = f"{GEMINI_API_BASE_URL}/{model}:generateContent"
    headers = {
        "x-goog-api-key": resolved_key,
        "Content-Type": "application/json",
    }
    payload = _to_gemini_payload(messages)

    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.post(url, headers=headers, json=payload)
        response.raise_for_status()
        data = response.json()

    parts = data["candidates"][0]["content"]["parts"]
    text = "".join(part.get("text", "") for part in parts)
    tokens = data.get("usageMetadata", {}).get("totalTokenCount", 0)

    return {
        "text": text,
        "tokens": tokens,
        "model": model,
        "provider": "gemini",
    }


async def call_provider(
    provider: str,
    model: str,
    messages: list[dict[str, Any]],
    api_key: str | None = None,
) -> dict[str, Any]:
    if provider == "openai":
        return await call_openai(messages, model=model, api_key=api_key)
    if provider == "gemini":
        return await call_gemini(messages, model=model, api_key=api_key)
    if provider == "nvidia":
        return await call_nvidia(messages, model=model, api_key=api_key)
    raise ValueError(f"Unsupported provider: {provider}")
