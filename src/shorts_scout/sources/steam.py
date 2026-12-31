"""Steam player counts and official game news. No key needed.

Tracks every game in known_games that has a steam_appid.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta

from pydantic import ValidationError

from shorts_scout.config import Game
from shorts_scout.http import FetchError, fetch
from shorts_scout.models import Item, Kind
from shorts_scout.sources.base import Collected, Context, SourceError
from shorts_scout.spikes import find_spike

log = logging.getLogger(__name__)

PLAYERS = "https://api.steampowered.com/ISteamUserStats/GetNumberOfCurrentPlayers/v1/"
NEWS = "https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"
OFFICIAL_FEED = "steam_community_announcements"
GIVE_UP_AFTER = 3  # failures in a row, which means Steam itself is down


def rounded(count: int) -> str:
    """Two leading digits, such as 41,872 -> 42,000."""
    digits = max(len(str(count)) - 2, 0)
    return f"{round(count, -digits):,}"


class SteamSource:
    name = "steam"

    def enabled(self, ctx: Context) -> bool:
        return ctx.config.steam.enabled and bool(self._games(ctx))

    @staticmethod
    def _games(ctx: Context) -> list[Game]:
        return [g for g in ctx.config.known_games if g.steam_appid]

    def collect(self, ctx: Context) -> Collected:
        result = Collected()
        failures = worked = 0
        for game in self._games(ctx):
            try:
                spike = self._players(ctx, game)
                if spike:
                    result.items.append(spike)
                if ctx.config.steam.news:
                    result.items += self._news(ctx, game)
            except FetchError as exc:
                if exc.status == 404:
                    result.messages.append(
                        f"{game.name}: Steam doesn't recognise steam_appid {game.steam_appid}"
                    )
                    continue
                result.messages.append(f"{game.name}: {exc}")
                failures += 1
                if failures >= GIVE_UP_AFTER:
                    result.messages.append("Steam seems to be down, so the rest were skipped.")
                    break
            else:
                failures = 0
                worked += 1
        if not worked:
            raise SourceError("; ".join(result.messages))
        return result

    def _get(self, ctx: Context, url: str, params: dict) -> dict:
        body = fetch(ctx.client, url, label="Steam", params=params, attempts=2)
        try:
            data = json.loads(body)
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise FetchError("Steam: unreadable response")
        return data

    def _players(self, ctx: Context, game: Game) -> Item | None:
        data = self._get(ctx, PLAYERS, {"appid": game.steam_appid})
        response = data.get("response")
        players = response.get("player_count") if isinstance(response, dict) else None
        if not isinstance(players, int) or players <= 0:
            return None  # zero means Steam is under maintenance, not that everyone left
        history = ctx.storage.player_history(game.steam_appid)
        ctx.storage.save_players(game.steam_appid, players, ctx.now)
        usual = find_spike(history, players, ctx.now, ctx.config.steam.spike)
        if usual is None:
            return None
        name = game.steam_name or game.name
        return Item(
            key=f"steam:players:{game.steam_appid}",
            source="steam",
            kind=Kind.PLAYERS,
            game=game.name,
            publisher="Steam players",
            title=f"{name} has {players:,} players on Steam, usually about {rounded(usual)} "
            "at this time of day",
            url=f"https://store.steampowered.com/app/{game.steam_appid}/",
            published_at=ctx.now,
        )

    def _news(self, ctx: Context, game: Game) -> list[Item]:
        data = self._get(
            ctx,
            NEWS,
            {"appid": game.steam_appid, "count": 5, "maxlength": 1, "feeds": OFFICIAL_FEED},
        )
        news = data.get("appnews")
        entries = news.get("newsitems") if isinstance(news, dict) else None
        oldest = ctx.now - timedelta(hours=ctx.config.steam.news_max_age_hours)
        name = game.steam_name or game.name
        items = []
        for entry in entries or []:
            try:
                published = datetime.fromtimestamp(entry["date"], UTC)
                if entry.get("feedname") != OFFICIAL_FEED or not oldest <= published <= ctx.now:
                    continue
                title = entry["title"]
                if name.lower() not in title.lower():
                    title = f"{name}: {title}"  # many are just "Patch notes 1.2"
                items.append(
                    Item(
                        key=f"steam:news:{entry['gid']}",
                        source="steam",
                        kind=Kind.OFFICIAL,
                        game=game.name,
                        publisher="Steam official news",
                        title=title,
                        url=entry["url"],
                        published_at=published,
                    )
                )
            except (KeyError, TypeError, ValueError, OverflowError, OSError, ValidationError):
                log.debug("Skipped a Steam news entry with missing details")
        return items
