from datetime import timedelta

import httpx
import pytest
from conftest import NOW, json_response, news

from shorts_scout.detect import find_candidates
from shorts_scout.sources.base import SourceError
from shorts_scout.sources.steam import SteamSource, rounded

CONFIG = {
    "known_games": [
        {"name": "Palworld", "steam_appid": 1},
        {"name": "Hunter", "steam_appid": 2, "steam_name": "Hunter Wilds"},
        {"name": "Console Only"},
    ],
    "steam": {"spike": {"min_history_days": 3}},
}
STAMP = int(NOW.timestamp())


def entry(gid="9", title="Patch notes 1.2", hours_ago=2, **changes):
    return {
        "gid": gid,
        "title": title,
        "url": "https://steam.example/news/9",
        "feedname": "steam_community_announcements",
        "date": STAMP - hours_ago * 3600,
    } | changes


def api(players=5000, entries=(), calls=None):
    def handler(request):
        if calls is not None:
            calls.append(request)
        if "GetNumberOfCurrentPlayers" in request.url.path:
            count = players(request) if callable(players) else players
            if isinstance(count, httpx.Response):
                return count
            return json_response({"response": {"player_count": count, "result": 1}})
        wanted = request.url.params["appid"] == "1"
        return json_response({"appnews": {"newsitems": list(entries) if wanted else []}})

    return handler


def with_history(ctx, appid=1, players=5000):
    for day in range(1, 5):
        ctx.storage.save_players(appid, players, NOW - timedelta(days=day))
    return ctx


def test_saves_counts_and_stays_silent_at_first(make_ctx):
    ctx = make_ctx(api(players=10**6), CONFIG)
    assert SteamSource().collect(ctx).items == []
    assert ctx.storage.player_history(1) == [(NOW, 10**6)]
    assert ctx.storage.player_history(2) == [(NOW, 10**6)]


def test_reports_a_spike_with_the_exact_game_name(make_ctx):
    ctx = with_history(make_ctx(api(players=81_204), CONFIG), appid=2, players=41_872)
    [item] = SteamSource().collect(ctx).items
    assert item.game == "Hunter"
    assert item.title.startswith("Hunter Wilds has 81,204 players on Steam, usually about 42,000")
    [candidate] = find_candidates([item], {}, ctx.config, NOW)
    assert (candidate.score, candidate.reasons) == (3, ["unusual rise in Steam players"])


def test_maintenance_zero_is_ignored(make_ctx):
    ctx = make_ctx(api(players=0), CONFIG)
    SteamSource().collect(ctx)
    assert ctx.storage.player_history(1) == []


def test_official_news_is_recent_official_and_names_the_game(make_ctx):
    entries = [
        entry(),
        entry("2", "Palworld Anniversary"),
        entry("3", "Old", hours_ago=72),
        entry("4", "Third party", feedname="pcgamer"),
        entry("5", "Bad link", url="javascript:x"),
        {"gid": "6"},
    ]
    items = SteamSource().collect(make_ctx(api(entries=entries), CONFIG)).items
    assert [i.title for i in items] == ["Palworld: Patch notes 1.2", "Palworld Anniversary"]


def test_one_wrong_id_is_explained_and_skipped(make_ctx):
    def players(request):
        missing = json_response({"response": {"result": 42}}, 404)
        return missing if request.url.params["appid"] == "1" else 5000

    ctx = make_ctx(api(players=players), CONFIG)
    assert SteamSource().collect(ctx).messages == [
        "Palworld: Steam doesn't recognise steam_appid 1"
    ]
    assert ctx.storage.player_history(2)


def test_stops_early_when_steam_is_down(make_ctx):
    calls = []
    games = [{"name": f"G{n}", "steam_appid": n} for n in range(1, 30)]
    ctx = make_ctx(api(lambda _: httpx.Response(503), calls=calls), {"known_games": games})
    with pytest.raises(SourceError, match="Steam seems to be down"):
        SteamSource().collect(ctx)
    assert len(calls) == 6  # 3 games x 2 attempts


def test_old_counts_are_purged(make_ctx):
    ctx = make_ctx(config=CONFIG)
    ctx.storage.save_players(1, 5, NOW - timedelta(days=29))
    ctx.storage.purge(NOW, 28)
    assert ctx.storage.player_history(1) == []


def test_a_sent_spike_or_similar_headline_does_not_block_another_game(make_ctx):
    ctx = make_ctx(
        config={"known_games": [{"name": "Rust"}, {"name": "Palworld"}], "my_games": ["Palworld"]}
    )
    sent = {
        "steam:players:1": "Rust has 9 players on Steam, usually about 4 at this time of day",
        "steam:news:1": "Rust: Steam Winter Sale starts now",
    }
    assert find_candidates([news("Palworld: Steam Winter Sale starts now")], sent, ctx.config, NOW)
    assert not find_candidates([news("Palworld sale", key="steam:news:1")], sent, ctx.config, NOW)


def test_rounding():
    assert [rounded(n) for n in (7, 987, 41_872)] == ["7", "990", "42,000"]
