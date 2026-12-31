import logging

import pytest
from conftest import NOW, FakeAI, chat, idea_data, json_response, news

from shorts_scout.discord import build_embed
from shorts_scout.logs import redact
from shorts_scout.pipeline import run_pipeline
from shorts_scout.report import render
from shorts_scout.sources.base import Collected, SourceError
from shorts_scout.sources.twitch import TwitchSource

CONFIG = {
    "my_games": ["Minecraft"],
    "known_games": [{"name": "Rust"}],
    "twitch": {"enabled": True},
}
KEYS = {"twitch_client_id": "client-id-1", "twitch_client_secret": "client-secret-1"}
CLIP = "TWITCHCLIPMARKER"


def twitch(calls=None):
    def handler(request):
        if calls is not None:
            calls.append(request)
        path = request.url.path
        if path == "/oauth2/token":
            return json_response({"access_token": "token-abc-123", "expires_in": 9})
        assert request.headers["Authorization"] == "Bearer token-abc-123"
        assert request.headers["Client-Id"] == "client-id-1"
        if path.endswith("/games/top"):
            names = ["Just Chatting", "Minecraft", "Rust"]
            return json_response({"data": [{"id": str(n), "name": x} for n, x in enumerate(names)]})
        if path.endswith("/streams"):
            return json_response({"data": [{"viewer_count": 4000}, {"viewer_count": 321}]})
        clip = {"title": CLIP, "view_count": 50, "url": "https://clips.twitch.tv/x"}
        return json_response({"data": [clip]})

    return handler


def test_off_by_default_and_skipped_without_credentials(make_ctx):
    assert not TwitchSource().enabled(make_ctx(config={}, **KEYS))
    assert not TwitchSource().enabled(make_ctx(config=CONFIG))
    assert TwitchSource().enabled(make_ctx(config=CONFIG, **KEYS))


def test_returns_local_notes_only(make_ctx):
    calls = []
    found = TwitchSource().collect(make_ctx(twitch(calls), CONFIG, **KEYS))
    assert found.items == []
    assert [(n.game, n.boost, len(n.lines)) for n in found.notes] == [
        ("Minecraft", 1, 2),
        ("Rust", 1, 1),
    ]
    assert "4,321 in the top 2 streams" in found.notes[0].lines[0]
    [clips] = [c for c in calls if c.url.path.endswith("/clips")]  # only for the user's games
    assert clips.url.params["started_at"] == "2026-12-29T20:00:00Z"
    assert all("client-secret-1" not in str(c.url) for c in calls)
    assert "token-abc-123" not in redact("token-abc-123")


def test_bad_credentials_are_explained(make_ctx):
    ctx = make_ctx(lambda _: json_response({"message": "invalid client"}, 400), CONFIG, **KEYS)
    with pytest.raises(SourceError, match="TWITCH_CLIENT_ID"):
        TwitchSource().collect(ctx)


class News:
    name = "rss"

    def enabled(self, ctx):
        return True

    def collect(self, ctx):
        return Collected(items=[news("Minecraft update is out")])


def test_twitch_data_never_leaves_or_gets_saved(make_ctx, make_ai, caplog):
    fake = FakeAI(chat({"ideas": [idea_data()]}))
    ctx = make_ctx(twitch(), CONFIG, **KEYS)
    ctx.ai, ctx.judge_prompt = make_ai(fake), "RULES"
    with caplog.at_level(logging.DEBUG):
        result = run_pipeline(ctx, [News(), TwitchSource()])
    [candidate] = result.candidates
    assert "busy on Twitch" in candidate.reasons
    assert CLIP in render(result)  # shown in the terminal

    [idea] = result.ideas
    ctx.storage.queue_idea(idea, urgent=False)
    ctx.storage.purge(NOW, 28)
    saved = "\n".join(ctx.storage.db.iterdump())
    sent_out = (fake.requests[0].content.decode(), str(build_embed(idea)), saved)
    for place in sent_out:
        assert "twitch" not in place.lower()
    for place in (*sent_out, caplog.text):
        assert CLIP not in place and "4,321" not in place
