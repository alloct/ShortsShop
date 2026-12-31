import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from shorts_scout import logs
from shorts_scout.config import Config, Secrets
from shorts_scout.http import make_client
from shorts_scout.models import Item
from shorts_scout.sources.base import Context
from shorts_scout.storage import Storage

NOW = datetime(2026, 12, 30, 20, 0, tzinfo=UTC)
KEY = "test-youtube-key-123"


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    """No real keys, no real waiting."""
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    monkeypatch.setattr("time.sleep", lambda _: None)
    monkeypatch.setattr(logs, "_known", set())


@pytest.fixture
def make_ctx(tmp_path):
    opened = []

    def build(handler=None, config=None, now=NOW, key=KEY):
        def refuse(request):
            raise AssertionError(f"unexpected network call to {request.url.host}")

        storage = Storage(tmp_path / "test.db")
        client = make_client(httpx.MockTransport(handler or refuse))
        opened.extend([storage, client])
        return Context(
            Config.model_validate(config or {}), Secrets(youtube_api_key=key), storage, client, now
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
