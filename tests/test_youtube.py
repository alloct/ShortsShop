import pytest
from conftest import KEY, NOW, api_video, json_response

from shorts_scout.sources.base import SourceError
from shorts_scout.sources.youtube import SEARCH_QUOTA, YouTubeSource, parse_duration, to_item


def config(**extra):
    return {"youtube": {"queries": ["one", "two"], **extra}}


def api(search, videos=()):
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path.endswith("/search"):
            return search(request) if callable(search) else json_response(search)
        wanted = request.url.params["id"].split(",")
        return json_response({"items": [v for v in videos if v["id"] in wanted]})

    return handler, calls


def found(*ids):
    return {"items": [{"id": {"videoId": i}} for i in ids]}


def error(status, reason):
    return lambda _: json_response({"error": {"errors": [{"reason": reason}]}}, status)


@pytest.mark.parametrize(
    ("text", "seconds"),
    [("PT45S", 45), ("PT3M", 180), ("PT3M1S", 181), ("P1DT1H", 90000), ("P0D", 0), ("x", None)],
)
def test_parse_duration(text, seconds):
    assert parse_duration(text) == seconds


def test_search_request_matches_the_docs(make_ctx):
    handler, calls = api(found("a"), [api_video("a")])
    result = YouTubeSource().collect(make_ctx(handler, config()))
    params = calls[0].url.params
    assert params["type"] == "video"
    assert params["order"] == "viewCount"
    assert params["videoDuration"] == "short"
    assert params["videoCategoryId"] == "20"
    assert params["publishedAfter"] == "2026-12-28T20:00:00Z"
    assert calls[0].headers["X-Goog-Api-Key"] == KEY
    assert all(KEY not in str(c.url) for c in calls)
    assert len(result.items) == 1  # found by both queries, kept once


def test_figures_are_kept_exactly_as_returned():
    item = to_item(api_video("a"))
    assert (item.youtube.view_count, item.youtube.like_count) == ("12345", "67")


def test_drops_long_live_and_incomplete_videos():
    assert to_item(api_video("a", duration="PT3M"))
    assert not to_item(api_video("a", duration="PT3M1S"))
    assert not to_item(api_video("a", duration="P0D"))
    assert not to_item(api_video("a", liveBroadcastContent="live"))
    assert not to_item({"id": "a"})


def test_hidden_like_count_is_fine():
    raw = api_video("a")
    del raw["statistics"]["likeCount"]
    assert to_item(raw).youtube.like_count is None


def test_budget_stops_searches_but_keeps_results(make_ctx):
    handler, calls = api(found("a"), [api_video("a")])
    ctx = make_ctx(handler, config(daily_search_budget=1))
    result = YouTubeSource().collect(ctx)
    assert len(result.items) == 1
    assert "budget (1) is used up" in result.messages[0]
    again = YouTubeSource().collect(ctx)
    assert again.items == []
    assert sum(c.url.path.endswith("/search") for c in calls) == 1


def test_retries_count_towards_the_budget(make_ctx):
    handler, _ = api(lambda _: json_response({}, 503))
    ctx = make_ctx(handler, config())
    with pytest.raises(SourceError):
        YouTubeSource().collect(ctx)
    assert ctx.storage.quota_used(SEARCH_QUOTA, NOW) == 6  # 2 queries x 3 attempts


@pytest.mark.parametrize(
    ("status", "reason", "expected"),
    [
        (400, "API_KEY_INVALID", "rejected the API key"),
        (403, "quotaExceeded", "resets at midnight Pacific"),
        (403, "accessNotConfigured", "isn't switched on"),
    ],
)
def test_errors_are_explained_and_stop_early(make_ctx, status, reason, expected):
    handler, calls = api(error(status, reason))
    with pytest.raises(SourceError, match=expected):
        YouTubeSource().collect(make_ctx(handler, config()))
    assert len(calls) == 1


def test_missing_key_is_explained(make_ctx):
    with pytest.raises(SourceError, match="YOUTUBE_API_KEY"):
        YouTubeSource().collect(make_ctx(config=config(), key=None))


def test_details_are_requested_in_batches_of_50(make_ctx):
    ids = [f"v{n}" for n in range(60)]
    handler, calls = api(found(*ids), [api_video(i) for i in ids])
    result = YouTubeSource().collect(make_ctx(handler, config()))
    assert len(result.items) == 60
    batches = [c for c in calls if c.url.path.endswith("/videos")]
    assert [len(c.url.params["id"].split(",")) for c in batches] == [50, 10]
