"""Any service with an OpenAI-style Chat Completions endpoint."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

import httpx

from shorts_scout.ai.base import (
    AIError,
    Endpoint,
    Kind,
    Level,
    Prompt,
    Reply,
    classify,
    error_text,
    post,
)


def _host(endpoint: Endpoint) -> str:
    return urlsplit(endpoint.base_url).hostname or ""


class OpenAICompatibleAdapter:
    levels = (Level.SCHEMA, Level.JSON_MODE, Level.PROMPT)

    def complete(
        self, client: httpx.Client, endpoint: Endpoint, model: str, level: Level, prompt: Prompt
    ) -> Reply:
        # OpenAI's own service replaced max_tokens. Compatible services still expect it.
        limit = "max_completion_tokens" if _host(endpoint) == "api.openai.com" else "max_tokens"
        body: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": prompt.system},
                {"role": "user", "content": prompt.user},
            ],
            limit: endpoint.max_output_tokens,
        }
        if level is Level.SCHEMA:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "result", "strict": True, "schema": prompt.schema},
            }
            if _host(endpoint) == "openrouter.ai":
                body["provider"] = {"require_parameters": True}
        elif level is Level.JSON_MODE:
            body["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {endpoint.api_key}"} if endpoint.api_key else {}
        url = f"{endpoint.base_url.rstrip('/')}/chat/completions"
        return _parse(post(client, url, endpoint, model, headers, body), model)


def _parse(data: dict[str, Any], model: str) -> Reply:
    choices = data.get("choices")
    choice = choices[0] if isinstance(choices, list) and choices else {}
    if not isinstance(choice, dict):
        choice = {}
    # OpenRouter can report a failure inside a "200 OK" response.
    error = data.get("error") or choice.get("error")
    if error:
        code = error.get("code") if isinstance(error, dict) else None
        raise classify(code if isinstance(code, int) else 502, error_text({"error": error}), model)
    message = choice.get("message")
    if not isinstance(message, dict):
        raise AIError("The AI's response had no message in it", Kind.INVALID)
    if message.get("refusal"):
        raise AIError("The AI declined to answer", Kind.INVALID)
    if choice.get("finish_reason") == "length":
        raise AIError("The AI's answer was cut off. Raise ai.max_output_tokens.", Kind.INVALID)
    text = message.get("content")
    if isinstance(text, list):
        text = "".join(p.get("text") or "" for p in text if isinstance(p, dict))
    if not isinstance(text, str) or not text.strip():
        raise AIError("The AI's answer was empty", Kind.INVALID)
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    return Reply(
        text, usage.get("prompt_tokens"), usage.get("completion_tokens"), usage.get("cost")
    )
