"""Starting points for known services. config.yaml can override every value.

Models are never listed here: they change too often.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit, urlunsplit

from shorts_scout.ai.base import Endpoint
from shorts_scout.config import AISettings, ConfigError, Secrets


class Preset(NamedTuple):
    base_url: str
    adapter: str = "openai_compatible"
    needs_key: bool = True


PRESETS = {
    "openrouter": Preset("https://openrouter.ai/api/v1"),
    "gemini": Preset("https://generativelanguage.googleapis.com/v1beta/openai"),
    "openai": Preset("https://api.openai.com/v1"),
    "groq": Preset("https://api.groq.com/openai/v1"),
    "mistral": Preset("https://api.mistral.ai/v1"),
    "deepseek": Preset("https://api.deepseek.com"),
    "ollama": Preset("http://localhost:11434/v1", needs_key=False),
    "lmstudio": Preset("http://localhost:1234/v1", needs_key=False),
    "anthropic": Preset("https://api.anthropic.com", adapter="anthropic"),
    "custom": Preset("", needs_key=False),
}


def in_docker() -> bool:
    return bool(os.environ.get("SHORTS_SCOUT_IN_DOCKER")) or Path("/.dockerenv").exists()


def reach_host(url: str) -> str:
    """Inside a container "localhost" is the container, so point at the computer running it."""
    parts = urlsplit(url)
    if parts.hostname not in ("localhost", "127.0.0.1", "::1"):
        return url
    port = f":{parts.port}" if parts.port else ""
    return urlunsplit(parts._replace(netloc=f"host.docker.internal{port}"))


def resolve(settings: AISettings, secrets: Secrets) -> Endpoint:
    preset = PRESETS[settings.preset]
    base_url = settings.base_url or preset.base_url
    if not base_url:
        raise ConfigError("The custom AI preset needs ai.base_url in config.yaml.")
    if not settings.model:
        raise ConfigError(
            "No AI model chosen yet. Set ai.model in config.yaml. For OpenRouter, pick one from "
            "https://openrouter.ai/models?supported_parameters=structured_outputs"
        )
    key = secrets.ai_api_key.get_secret_value() if secrets.ai_api_key else None
    if preset.needs_key and not key and not settings.base_url:
        raise ConfigError(f"{settings.preset} needs a key. Add AI_API_KEY to your .env file.")
    return Endpoint(
        adapter=settings.adapter or preset.adapter,
        base_url=reach_host(base_url) if in_docker() else base_url,
        models=(settings.model, *settings.fallback_models),
        api_key=key,
        timeout=settings.timeout,
        max_output_tokens=settings.max_output_tokens,
        extra_headers=settings.extra_headers,
        extra_body=settings.extra_body,
    )
