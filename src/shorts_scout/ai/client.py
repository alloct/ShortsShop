"""Asks the AI for validated JSON: output levels, retries, fallbacks and request caps."""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from shorts_scout.ai.base import Adapter, AIError, Endpoint, Kind, Level, Prompt
from shorts_scout.storage import Storage, utc_day

log = logging.getLogger(__name__)

AI_QUOTA = "ai"
MAX_WAIT = 60.0
TRIES_PER_MODEL = 2  # for temporary errors


class CapReached(AIError):
    def __init__(self, message: str, daily: bool):
        super().__init__(message, Kind.ACCOUNT)
        self.daily = daily


@dataclass(frozen=True)
class Answer[T]:
    value: T
    model: str
    level: Level


def json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """A plain schema that strict modes accept: no references, no extra annotations."""
    raw = model.model_json_schema()
    definitions = raw.pop("$defs", {})

    def tidy(node: Any) -> Any:
        if isinstance(node, list):
            return [tidy(n) for n in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return tidy(definitions[node["$ref"].rsplit("/", 1)[-1]])
        clean = {}
        for key, value in node.items():
            if key == "properties":
                clean[key] = {name: tidy(prop) for name, prop in value.items()}
            elif key not in ("title", "default"):
                clean[key] = tidy(value)
        if clean.get("type") == "object":
            clean["additionalProperties"] = False
            clean["required"] = list(clean["properties"])
        return clean

    return tidy(raw)


def extract_json(text: str) -> Any:
    """Find the JSON object in an answer that may have extra text around it."""
    text = re.sub(r"<think(?:ing)?>.*?</think(?:ing)?>", "", text, flags=re.S | re.I).strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    decoder = json.JSONDecoder()
    start = text.find("{")
    while start != -1:
        try:
            return decoder.raw_decode(text, start)[0]
        except ValueError:
            start = text.find("{", start + 1)
    raise ValueError("no JSON object found")


def _problems(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        # Leaves out the input itself, which may contain untrusted text.
        return "; ".join(
            f"{'.'.join(map(str, e['loc'])) or 'answer'}: {e['msg']}" for e in exc.errors()[:8]
        )
    return str(exc) if isinstance(exc, AIError) else "the answer was not valid JSON"


class AIClient:
    def __init__(
        self,
        adapter: Adapter,
        endpoint: Endpoint,
        storage: Storage,
        client: httpx.Client,
        now: datetime,
        *,
        max_per_run: int,
        max_per_day: int,
        sleep: Callable[[float], None] | None = None,
    ):
        self.adapter = adapter
        self.endpoint = endpoint
        self.storage = storage
        self.client = client
        self.now = now
        self.max_per_run = max_per_run
        self.max_per_day = max_per_day
        self.used = 0
        self._sleep = sleep

    def ask[T: BaseModel](
        self, system: str, user: str, schema: type[T], check: Callable[[T], None] | None = None
    ) -> Answer[T]:
        """Return a validated answer or raise AIError. `check` may raise ValueError."""
        self._invalid_retry_left = True
        last: AIError | None = None
        for model in self.endpoint.models:
            try:
                return self._ask_model(model, system, user, schema, check)
            except AIError as exc:
                if exc.kind in (Kind.ACCOUNT, Kind.INVALID):
                    raise
                log.warning("AI model %s: %s", model, exc)
                last = exc
        raise last or AIError("No AI model is set", Kind.ACCOUNT)

    def _ask_model(self, model, system, user, schema, check):
        key = f"{self.endpoint.adapter}|{self.endpoint.base_url}|{model}"
        levels = list(self.adapter.levels)
        saved = self.storage.ai_level(key, self.now)
        if saved in levels:
            levels = levels[levels.index(saved) :]
        prompt = Prompt(system, user, json_schema(schema))
        format_note = (
            "\n\nAnswer with one JSON object and nothing else. It must match this JSON schema:\n"
            + json.dumps(prompt.schema)
        )
        tries = 0
        feedback = ""
        while True:
            level = levels[0]
            # Strict mode enforces the schema itself. Elsewhere the model must be shown it.
            shown = format_note if feedback or level is not Level.SCHEMA else ""
            self._take_request()
            try:
                reply = self.adapter.complete(
                    self.client,
                    self.endpoint,
                    model,
                    level,
                    replace(prompt, system=system + shown, user=user + feedback),
                )
                log.info(
                    "AI request: model=%s output=%s tokens_in=%s tokens_out=%s cost=%s",
                    model,
                    level.value,
                    reply.input_tokens,
                    reply.output_tokens,
                    "not reported" if reply.cost is None else f"${reply.cost}",
                )
                value = schema.model_validate(extract_json(reply.text))
                if check:
                    check(value)
            except AIError as exc:
                if exc.kind is Kind.UNSUPPORTED and len(levels) > 1:
                    log.info("%s has no %s. Trying %s.", model, level.value, levels[1].value)
                    levels.pop(0)
                    continue
                if exc.kind is Kind.RETRY:
                    tries += 1
                    wait = 2.0**tries if exc.wait is None else exc.wait
                    if tries >= TRIES_PER_MODEL or wait > MAX_WAIT:
                        raise
                    log.info("%s Trying again in %.0f seconds.", exc, wait)
                    (self._sleep or time.sleep)(wait)
                    continue
                if exc.kind is not Kind.INVALID:
                    raise
                feedback = self._feedback(exc)
            except ValueError as exc:  # bad JSON, or it broke a rule
                feedback = self._feedback(exc)
            else:
                self.storage.save_ai_level(key, level.value, self.now)
                return Answer(value, model, level)

    def _feedback(self, exc: Exception) -> str:
        problems = _problems(exc)
        if not self._invalid_retry_left:
            raise AIError(f"The AI's answer was unusable twice: {problems}", Kind.INVALID) from None
        self._invalid_retry_left = False
        log.warning("The AI's answer was unusable, asking once more: %s", problems)
        return f"\n\nYour previous answer was rejected: {problems}. Send a corrected answer."

    def _take_request(self) -> None:
        if self.used >= self.max_per_run:
            raise CapReached(
                f"Reached the limit of {self.max_per_run} AI requests for this run.", daily=False
            )
        if not self.storage.take_quota(AI_QUOTA, self.max_per_day, self.now, utc_day(self.now)):
            raise CapReached(
                f"Reached the limit of {self.max_per_day} AI requests for today. "
                "It resets at midnight UTC.",
                daily=True,
            )
        self.used += 1
