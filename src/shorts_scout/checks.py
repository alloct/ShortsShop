"""Live checks for keys and services, shared by setup and doctor."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx
from pydantic import BaseModel, SecretStr

from shorts_scout.ai import ADAPTERS
from shorts_scout.ai.anthropic import API_VERSION
from shorts_scout.ai.base import AIError, Endpoint
from shorts_scout.ai.client import AIClient
from shorts_scout.config import Config, Feed, Secrets
from shorts_scout.http import FetchError, fetch
from shorts_scout.sources.base import Context, SourceError
from shorts_scout.sources.rss import parse_feed
from shorts_scout.sources.steam import PLAYERS
from shorts_scout.sources.twitch import TwitchSource
from shorts_scout.sources.youtube import API as YOUTUBE_API
from shorts_scout.sources.youtube import explain
from shorts_scout.storage import Storage


class CheckFailed(Exception):
    """The message says what is wrong and how to fix it."""


class _Ping(BaseModel):
    ready: bool
    word: str


@dataclass(frozen=True)
class ModelInfo:
    id: str
    free: bool = False
    structured: bool = False
    retires: str | None = None


def check_youtube(client: httpx.Client, key: str) -> str:
    """Uses 1 of the 10,000 daily units, and none of the 100 daily searches."""
    try:
        fetch(
            client,
            f"{YOUTUBE_API}/videos",
            label="YouTube",
            params={"part": "id", "chart": "mostPopular", "maxResults": 1},
            headers={"X-Goog-Api-Key": key},
            attempts=2,
        )
    except (FetchError, UnicodeEncodeError) as exc:
        text = explain(exc) if isinstance(exc, FetchError) else "That key has invalid characters."
        raise CheckFailed(text) from None
    return "The key works."


def check_feed(client: httpx.Client, feed: Feed, now: datetime, max_age_hours: int) -> str:
    try:
        body = fetch(client, feed.url, label=feed.name, attempts=2)
        recent = parse_feed(feed, body, now, max_age_hours)
    except (FetchError, SourceError) as exc:
        raise CheckFailed(f"{exc}. If this lasts, remove the feed from config.yaml.") from None
    return f"{len(recent)} recent headlines."


def check_steam(client: httpx.Client, appid: int) -> str:
    try:
        fetch(client, PLAYERS, label="Steam", params={"appid": appid}, attempts=2)
    except FetchError as exc:
        raise CheckFailed(f"{exc}. Steam is often down briefly on Tuesdays.") from None
    return "Steam answers. No key needed."


def check_twitch(ctx: Context) -> str:
    try:
        TwitchSource().sign_in(ctx)
    except (SourceError, FetchError) as exc:
        raise CheckFailed(str(exc)) from None
    return "The credentials work."


def check_webhook(client: httpx.Client, url: str) -> str:
    """Looks the webhook up without posting anything."""
    try:
        body = fetch(client, str(httpx.URL(url).copy_with(query=None)), label="Discord", attempts=2)
        name = json.loads(body).get("name") or "unnamed"
    except FetchError as exc:
        if exc.status in (401, 403, 404):
            raise CheckFailed(
                "Discord doesn't know this webhook. Create a new one and update "
                "DISCORD_WEBHOOK_URL in your .env file."
            ) from None
        raise CheckFailed(str(exc)) from None
    except (ValueError, AttributeError):
        raise CheckFailed("Discord sent an unreadable response. Try again later.") from None
    return f'The webhook "{name}" exists.'


def check_ai(
    client: httpx.Client, endpoint: Endpoint, storage: Storage, config: Config, now: datetime
) -> str:
    """Make a small real request and report which output level worked."""
    ai = AIClient(
        ADAPTERS[endpoint.adapter],
        endpoint,
        storage,
        client,
        now,
        max_per_run=config.ai.max_requests_per_run,
        max_per_day=config.ai.max_requests_per_day,
    )
    try:
        answer = ai.ask(
            "This is a connection test. Reply in the requested JSON format.",
            'Set "ready" to true and "word" to "hello".',
            _Ping,
        )
    except AIError as exc:
        raise CheckFailed(str(exc)) from None
    text = f"{answer.model} returned valid output using {answer.level.value}."
    if answer.model != endpoint.models[0]:
        text += f" It is a fallback: {endpoint.models[0]} did not work."
    return text


def _get_json(client: httpx.Client, url: str, headers: dict[str, str] | None = None) -> Any:
    try:
        return json.loads(fetch(client, url, label="AI service", headers=headers, attempts=2))
    except (FetchError, ValueError, UnicodeEncodeError):
        return None


def openrouter_quota(client: httpx.Client, key: str) -> str | None:
    """Free-model requests left today, if OpenRouter reports it."""
    reply = _get_json(
        client, "https://openrouter.ai/api/v1/key", {"Authorization": f"Bearer {key}"}
    )
    try:
        free = reply["data"]["free_model_daily_requests"]
        return f"{int(free['remaining'])} of {int(free['limit'])} free-model requests left today"
    except (KeyError, TypeError, ValueError):
        return None


def list_models(client: httpx.Client, endpoint: Endpoint) -> list[ModelInfo]:
    """Ask the service which models it has. Empty if it doesn't say."""
    base = endpoint.base_url.rstrip("/")
    if endpoint.adapter == "anthropic":
        headers = {"x-api-key": endpoint.api_key or "", "anthropic-version": API_VERSION}
        reply = _get_json(client, f"{base}/v1/models?limit=100", headers)
    else:
        key = endpoint.api_key
        reply = _get_json(
            client, f"{base}/models", {"Authorization": f"Bearer {key}"} if key else None
        )
    rows = reply.get("data") if isinstance(reply, dict) else None
    models = [m for m in map(_model_info, rows if isinstance(rows, list) else []) if m]
    return models


def _model_info(row: Any) -> ModelInfo | None:
    # Names come from outside, so accept only what a model ID can contain.
    if not isinstance(row, dict) or not re.fullmatch(r"[\w.:/@~+-]{1,200}", str(row.get("id", ""))):
        return None
    outputs = (row.get("architecture") or {}).get("output_modalities")
    if outputs and "text" not in outputs:
        return None
    pricing = row.get("pricing") or {}
    retires = row.get("expiration_date")
    return ModelInfo(
        id=row["id"],
        free=_is_zero(pricing.get("prompt")) and _is_zero(pricing.get("completion")),
        structured="structured_outputs" in (row.get("supported_parameters") or []),
        retires=str(retires)[:10] if retires else None,
    )


def _is_zero(price: Any) -> bool:
    try:
        return float(price) == 0
    except (TypeError, ValueError):
        return False


def with_secret(secrets: Secrets, **values: str | None) -> Secrets:
    return secrets.model_copy(
        update={name: SecretStr(value) if value else None for name, value in values.items()}
    )
