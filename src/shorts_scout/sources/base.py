"""The interface every source implements."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

import httpx

from shorts_scout.ai.client import AIClient
from shorts_scout.config import Config, Secrets
from shorts_scout.models import Item, LocalNote
from shorts_scout.storage import Storage


class SourceError(Exception):
    """The source could not run. The message is shown to the user."""


@dataclass
class Context:
    config: Config
    secrets: Secrets
    storage: Storage
    client: httpx.Client
    now: datetime
    ai: AIClient | None = None
    judge_prompt: str = ""


@dataclass
class Collected:
    items: list[Item] = field(default_factory=list)
    notes: list[LocalNote] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)  # partial problems worth showing


class Source(Protocol):
    name: str

    def enabled(self, ctx: Context) -> bool: ...

    def collect(self, ctx: Context) -> Collected:
        """Return items, or raise. The pipeline catches errors, so a failure stays contained."""
        ...
