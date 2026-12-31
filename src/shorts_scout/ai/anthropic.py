"""Anthropic's native Messages API."""

from __future__ import annotations

from typing import Any

import httpx

from shorts_scout.ai.base import AIError, Endpoint, Kind, Level, Prompt, Reply, post

API_VERSION = "2026-10-21"

_STOP_REASONS = {
    "max_tokens": "The AI's answer was cut off. Raise ai.max_output_tokens.",
    "refusal": "The AI declined to answer",
    "schema_enforcement_failed": "The AI couldn't match the requested format",
}


class AnthropicAdapter:
    levels = (Level.SCHEMA, Level.PROMPT)  # there is no separate JSON mode

    def complete(
        self, client: httpx.Client, endpoint: Endpoint, model: str, level: Level, prompt: Prompt
    ) -> Reply:
        body: dict[str, Any] = {
            "model": model,
            "max_tokens": endpoint.max_output_tokens,
            "system": prompt.system,
            "messages": [{"role": "user", "content": prompt.user}],
        }
        if level is Level.SCHEMA:
            body["output_config"] = {"format": {"type": "json_schema", "schema": prompt.schema}}
        headers = {"x-api-key": endpoint.api_key or "", "anthropic-version": API_VERSION}
        url = f"{endpoint.base_url.rstrip('/')}/v1/messages"
        data = post(client, url, endpoint, model, headers, body)

        reason = data.get("stop_reason")
        if reason != "end_turn":
            raise AIError(
                _STOP_REASONS.get(reason, f"The AI stopped early ({reason})"), Kind.INVALID
            )
        blocks = data.get("content") or []
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        if not text.strip():
            raise AIError("The AI's answer was empty", Kind.INVALID)
        usage = data.get("usage") or {}
        return Reply(text, usage.get("input_tokens"), usage.get("output_tokens"))
