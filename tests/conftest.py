import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from shorts_scout import logs
from shorts_scout.ai.base import Endpoint
from shorts_scout.ai.client import AIClient
from shorts_scout.config import Config, Secrets
from shorts_scout.http import make_client
from shorts_scout.models import Idea, Item, ReadyIdea
from shorts_scout.sources.base import Context
from shorts_scout.storage import Storage

NOW = datetime(2026, 12, 30, 20, 0, tzinfo=UTC)
KEY = "test-youtube-key-123"


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    """No real keys, no real waiting."""
    for name in (
        "YOUTUBE_API_KEY",
        "AI_API_KEY",
        "DISCORD_WEBHOOK_URL",
        "SHORTS_SCOUT_IN_DOCKER",
        "TWITCH_CLIENT_ID",
        "TWITCH_CLIENT_SECRET",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("time.sleep", lambda _: None)
    monkeypatch.setattr(logs, "_known", set())


@pytest.fixture
def make_ctx(tmp_path):
    opened = []

    def build(handler=None, config=None, now=NOW, key=KEY, **secrets):
        def refuse(request):
            raise AssertionError(f"unexpected network call to {request.url.host}")

        storage = Storage(tmp_path / "test.db")
        client = make_client(httpx.MockTransport(handler or refuse))
        opened.extend([storage, client])
        return Context(
            Config.model_validate(config or {}),
            Secrets(youtube_api_key=key, **secrets),
            storage,
            client,
            now,
        )

    yield build
    for thing in opened:
        thing.close()


def news(title, publisher="Outlet A", hours_ago=2, key=None):
    return Item(
        key=key or f"rss:{publisher}:{title}",
        source="rss",
        publisher=publisher,
        title=title,
        url="https://example.com/story",
        published_at=NOW - timedelta(hours=hours_ago),
    )


def video(video_id="v1", title="Minecraft trick", views="1000"):
    return Item(
        key=f"youtube:{video_id}",
        source="youtube",
        kind="video title",
        publisher="YouTube",
        title=title,
        url=f"https://www.youtube.com/watch?v={video_id}",
        published_at=NOW - timedelta(hours=3),
        youtube={"channel": "Someone", "duration_seconds": 30, "view_count": views},
    )


def api_video(video_id, title="Minecraft trick", duration="PT45S", **snippet):
    return {
        "id": video_id,
        "snippet": {
            "title": title,
            "channelTitle": "Someone",
            "publishedAt": "2026-12-30T10:00:00Z",
            "liveBroadcastContent": "none",
            **snippet,
        },
        "contentDetails": {"duration": duration},
        "statistics": {"viewCount": "12345", "likeCount": "67"},
    }


def json_response(data, status=200, headers=None):
    return httpx.Response(status, content=json.dumps(data).encode(), headers=headers)


def idea_data(**changes):
    return {
        "title": "Secret room",
        "is_rumour": False,
        "hook_line": "This isn't on the map.",
        "hook_visual": "A wall opens",
        "beats": [
            {"start_second": 0, "end_second": 2, "action": "Hook"},
            {"start_second": 2, "end_second": 25, "action": "Show the room"},
        ],
        "footage_needed": ["My own clip"],
        "why_now": "The update is new.",
        "relevant_for_hours": 48,
        "confidence": "medium",
        "confidence_reason": "Fits the channel.",
        "to_check": [],
        "source_ids": ["c1.1"],
    } | changes


def ready(items=None, created_at=NOW, **changes):
    return ReadyIdea(
        idea=Idea.model_validate(idea_data(**changes)),
        items=items or [news("Minecraft update")],
        model="m",
        created_at=created_at,
    )


def chat(content, **extra):
    """A Chat Completions answer."""
    text = content if isinstance(content, str) else json.dumps(content)
    return json_response(
        {
            "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            **extra,
        }
    )


class FakeAI:
    """Plays back responses in order and remembers every request."""

    def __init__(self, *responses):
        self.responses, self.requests = list(responses), []

    def __call__(self, request):
        self.requests.append(request)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    @property
    def bodies(self):
        return [json.loads(r.content) for r in self.requests]


@pytest.fixture
def make_ai(tmp_path):
    from shorts_scout.ai import ADAPTERS

    opened = []

    def build(handler, *models, adapter="openai_compatible", run=4, day=40, now=NOW, **options):
        options = {"base_url": "https://ai.example/v1", "api_key": "ai-secret-key"} | options
        storage = Storage(tmp_path / "ai.db")
        client = make_client(httpx.MockTransport(handler))
        opened.extend([storage, client])
        waits = []
        ai = AIClient(
            ADAPTERS[adapter],
            Endpoint(adapter=adapter, models=models or ("model-a",), **options),
            storage,
            client,
            now,
            max_per_run=run,
            max_per_day=day,
            sleep=waits.append,
        )
        ai.waits = waits
        return ai

    yield build
    for thing in opened:
        thing.close()
