"""The interface AI adapters share, and how their errors are sorted."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol

import httpx

from shorts_scout.http import retry_after
from shorts_scout.logs import redact


class Level(StrEnum):
    """Ways to ask for JSON, strongest first."""

    SCHEMA = "strict JSON schema"
    JSON_MODE = "JSON mode"
    PROMPT = "plain prompt"


class Kind(StrEnum):
    RETRY = "retry"  # temporary: wait and try again
    UNSUPPORTED = "unsupported"  # this output level isn't available
    INVALID = "invalid"  # an answer arrived but it is unusable
    MODEL = "model"  # this model won't work, another might
    ACCOUNT = "account"  # nothing will work until the user fixes something


class AIError(Exception):
    def __init__(self, message: str, kind: Kind, wait: float | None = None):
        super().__init__(redact(message))
        self.kind = kind
        self.wait = wait


@dataclass(frozen=True)
class Endpoint:
    """Everything an adapter needs, after presets and overrides are combined."""

    adapter: str
    base_url: str
    models: tuple[str, ...]
    api_key: str | None = field(repr=False, default=None)
    timeout: float = 120.0
    max_output_tokens: int = 8000
    extra_headers: dict[str, str] = field(default_factory=dict, repr=False)
    extra_body: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Prompt:
    system: str
    user: str
    schema: dict[str, Any]


@dataclass(frozen=True)
class Reply:
    text: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost: float | None = None


class Adapter(Protocol):
    levels: tuple[Level, ...]

    def complete(
        self, client: httpx.Client, endpoint: Endpoint, model: str, level: Level, prompt: Prompt
    ) -> Reply:
        """Make exactly one request. Raise AIError on any problem."""
        ...


_FEATURE = re.compile(
    r"response_format|json_schema|json_object|json mode|json schema|structured.?output"
    r"|output_config|output format",
    re.I,
)
_UNSUPPORTED = re.compile(
    r"not (?:currently )?support|unsupported|does(?:n't| not) support|unavailable|not available"
    r"|must be ['\"]|unknown|unrecognized|not permitted|not allowed|not enabled",
    re.I,
)


def merge(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    """Combine settings. The user's extra_body wins, section by section."""
    merged = dict(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def error_text(data: Any) -> str:
    error = data.get("error", data) if isinstance(data, dict) else data
    if isinstance(error, dict):
        details = [str(error.get("message", ""))]
        metadata = error.get("metadata")
        if isinstance(metadata, dict) and metadata.get("raw"):
            details.append(str(metadata["raw"]))
        return " ".join(details)[:500]
    return str(error)[:500]


def classify(status: int, text: str, model: str, headers: httpx.Headers | None = None) -> AIError:
    """Turn an HTTP status and message into an AIError with a plain-English explanation."""
    if status == 401:
        return AIError(
            "The AI service rejected the key. Check AI_API_KEY in your .env file.", Kind.ACCOUNT
        )
    if status == 402:
        return AIError(
            "Your AI account is out of credits. Add credits, or switch to a free or local model.",
            Kind.ACCOUNT,
        )
    if status in (400, 404, 422) and (
        (_FEATURE.search(text) and _UNSUPPORTED.search(text))
        # OpenRouter's wording when no host of the model offers what was asked for.
        or re.search(r"no endpoints found.*(?:requested|support).*parameters", text, re.I | re.S)
    ):
        return AIError(f"{model} doesn't support this output type", Kind.UNSUPPORTED)
    if status == 400 and re.search(
        r"json_validate_failed|failed to (?:generate|validate) json", text, re.I
    ):
        return AIError("The model couldn't produce valid JSON", Kind.INVALID)
    if status == 404:
        return AIError(
            f'The model "{model}" wasn\'t found. Check ai.model and ai.base_url in config.yaml.',
            Kind.MODEL,
        )
    if status in (408, 429) or status >= 500:
        reason = "is limiting requests" if status == 429 else "is having problems"
        kind = Kind.RETRY
        wait = None
        if headers is not None:
            wait = retry_after(headers)
            if wait is None:
                wait = _reset_wait(headers.get("X-RateLimit-Reset"))
            if headers.get("X-Should-Retry", "").lower() == "false":
                kind = Kind.MODEL
        return AIError(f"The AI service {reason} (HTTP {status}). {text}".strip(), kind, wait)
    return AIError(f"The AI service refused the request (HTTP {status}). {text}", Kind.MODEL)


def _reset_wait(value: str | None) -> float | None:
    """OpenRouter sends the reset time as milliseconds since 1970."""
    try:
        moment = float(value or "") / 1000
    except ValueError:
        return None
    wait = moment - time.time()
    return wait if wait > 0 else None


def post(
    client: httpx.Client, url: str, endpoint: Endpoint, model: str, headers: dict, body: dict
) -> dict[str, Any]:
    try:
        response = client.post(
            url,
            json=merge(body, endpoint.extra_body),
            headers=headers | endpoint.extra_headers,
            timeout=endpoint.timeout,
            follow_redirects=False,  # never carry the key to another address
        )
    except httpx.TimeoutException:
        raise AIError(
            f"The AI took longer than {endpoint.timeout:.0f} seconds. You can raise ai.timeout.",
            Kind.RETRY,
        ) from None
    except httpx.HTTPError as exc:
        raise AIError(
            f"Couldn't reach the AI service ({type(exc).__name__}). Check ai.base_url. "
            "If it's a local model, make sure it's running.",
            Kind.RETRY,
        ) from None
    except (httpx.InvalidURL, UnicodeEncodeError):
        raise AIError("ai.base_url, a header or the AI key isn't valid.", Kind.ACCOUNT) from None
    try:
        data = response.json()
    except ValueError:
        data = {}
    if not response.is_success:
        raise classify(response.status_code, error_text(data), model, response.headers)
    if not isinstance(data, dict) or not data:
        raise AIError("The AI service sent an unreadable response. Check ai.base_url.", Kind.MODEL)
    return data
