from typing import Any
import os
from dotenv import load_dotenv

load_dotenv()

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
NVIDIA_API_KEY = os.getenv("NVIDIA_API_KEY", "")
REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")

VIRTUAL_KEYS: dict[str, int] = {
    "sk-team-alpha": 10,
    "sk-team-beta": 3,
}

PROVIDER_CHAIN: list[dict[str, Any]] = [
    {
        "name": "openai",
        "model": "gpt-4o-mini",
        "api_key": os.getenv("OPENAI_API_KEY", ""),
        "cost_per_1k_tokens": 0.00015,
    },
    {
        "name": "gemini",
        "model": "gemini-3.5-flash-lite",
        "api_key": os.getenv("GEMINI_API_KEY", ""),
        "cost_per_1k_tokens": 0.00030,
    },
]
