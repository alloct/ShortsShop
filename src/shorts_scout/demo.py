"""Runs the real pipeline on bundled fake data. No keys and no network."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from importlib.resources import files

from shorts_scout.config import Config, Secrets
from shorts_scout.http import make_client
from shorts_scout.models import Item, RunResult
from shorts_scout.pipeline import run_pipeline
from shorts_scout.sources.base import Collected, Context
from shorts_scout.storage import Storage


class DemoSource:
    def __init__(self, name: str, raw_items: list[dict]):
        self.name = name
        self._raw = raw_items

    def enabled(self, config: Config) -> bool:
        return True

    def collect(self, ctx: Context) -> Collected:
        return Collected(
            items=[
                Item(
                    source=self.name,
                    published_at=ctx.now - timedelta(hours=raw["hours_ago"]),
                    **{k: v for k, v in raw.items() if k != "hours_ago"},
                )
                for raw in self._raw
            ]
        )


def run_demo(now: datetime | None = None) -> RunResult:
    text = files("shorts_scout").joinpath("demo_data/demo.json").read_text(encoding="utf-8")
    data = json.loads(text)
    storage = Storage(":memory:")
    try:
        with make_client() as client:
            ctx = Context(
                config=Config.model_validate(data["config"]),
                secrets=Secrets(),
                storage=storage,
                client=client,
                now=now or datetime.now(UTC),
            )
            sources = [DemoSource(name, items) for name, items in data["sources"].items()]
            return run_pipeline(ctx, sources)
    finally:
        storage.close()
