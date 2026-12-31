"""Recent gaming videos from the official YouTube Data API.

The API has no "is a Short" flag, so results are only "likely Shorts": 180 seconds or less.
Figures are stored exactly as returned and are never used in calculations or ranking.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, timedelta

from pydantic import ValidationError

from shorts_scout.http import FetchError, fetch
from shorts_scout.models import Item, Kind, YouTubeInfo
from shorts_scout.sources.base import Collected, Context, SourceError

log = logging.getLogger(__name__)

API = "https://www.googleapis.com/youtube/v3"
GAMING_CATEGORY = "20"
MAX_SECONDS = 180
SEARCH_QUOTA = "youtube.search"

_DURATION = re.compile(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?")


class BudgetSpent(Exception):
    pass


def parse_duration(value: str) -> int | None:
    match = _DURATION.fullmatch(value)
    if not match:
        return None
    days, hours, minutes, seconds = (int(g or 0) for g in match.groups())
    return ((days * 24 + hours) * 60 + minutes) * 60 + seconds


def explain(exc: FetchError) -> str:
    """Turn a YouTube error into plain English."""
    text = exc.body.decode("utf-8", "replace")
    if "API_KEY_INVALID" in text or "API key not valid" in text:
        return "YouTube rejected the API key. Check YOUTUBE_API_KEY in your .env file."
    if "SERVICE_DISABLED" in text or "accessNotConfigured" in text:
        return "The YouTube Data API v3 isn't switched on in your Google Cloud project."
    if "quotaExceeded" in text:
        return "YouTube's daily quota is used up. It resets at midnight Pacific time."
    if exc.status == 403:
        return "YouTube refused the request. Check the restrictions on your API key."
    return str(exc)


class YouTubeSource:
    name = "youtube"

    def enabled(self, ctx: Context) -> bool:
        return ctx.config.youtube.enabled and bool(ctx.config.youtube.queries)

    def collect(self, ctx: Context) -> Collected:
        if not ctx.secrets.youtube_api_key:
            raise SourceError("No YouTube key found. Add YOUTUBE_API_KEY to your .env file.")
        result = Collected()
        ids: dict[str, None] = {}  # ordered and unique
        failures = 0
        queries = ctx.config.youtube.queries
        for query in queries:
            try:
                ids.update(dict.fromkeys(self._search(ctx, query)))
            except BudgetSpent:
                budget = ctx.config.youtube.daily_search_budget
                result.messages.append(
                    f"Daily YouTube search budget ({budget}) is used up. "
                    "It resets at midnight Pacific time."
                )
                break
            except FetchError as exc:
                failures += 1
                message = explain(exc)
                if exc.status in (400, 401, 403):
                    raise SourceError(message) from None  # every other query would fail too
                result.messages.append(message)
        if failures == len(queries):
            raise SourceError("; ".join(dict.fromkeys(result.messages)))
        try:
            result.items = self._details(ctx, list(ids))
        except FetchError as exc:
            raise SourceError(explain(exc)) from None
        return result

    def _get(self, ctx: Context, path: str, params: dict, before=None) -> list[dict]:
        key = ctx.secrets.youtube_api_key.get_secret_value()
        # The key goes in a header, so it can't leak through a logged URL.
        body = fetch(
            ctx.client,
            f"{API}/{path}",
            label="YouTube",
            params=params,
            headers={"X-Goog-Api-Key": key},
            before_attempt=before,
        )
        try:
            return json.loads(body).get("items", [])
        except (ValueError, AttributeError):
            raise FetchError("YouTube: unreadable response") from None

    def _search(self, ctx: Context, query: str) -> list[str]:
        settings = ctx.config.youtube

        def spend() -> None:
            if not ctx.storage.take_quota(SEARCH_QUOTA, settings.daily_search_budget, ctx.now):
                raise BudgetSpent

        after = (ctx.now - timedelta(hours=settings.lookback_hours)).astimezone(UTC)
        found = self._get(
            ctx,
            "search",
            {
                "part": "snippet",
                "type": "video",
                "order": "viewCount",
                "videoDuration": "short",
                "videoCategoryId": GAMING_CATEGORY,
                "publishedAfter": after.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "q": query,
                "regionCode": settings.region,
                "relevanceLanguage": settings.language,
                "maxResults": settings.results_per_query,
            },
            before=spend,
        )
        return [v["id"]["videoId"] for v in found if v.get("id", {}).get("videoId")]

    def _details(self, ctx: Context, ids: list[str]) -> list[Item]:
        items = []
        for start in range(0, len(ids), 50):
            videos = self._get(
                ctx,
                "videos",
                {
                    "part": "snippet,contentDetails,statistics",
                    "id": ",".join(ids[start : start + 50]),
                },
            )
            for video in videos:
                item = to_item(video)
                if item:
                    items.append(item)
        return items


def to_item(video: dict) -> Item | None:
    """Convert an API video, or return None if it isn't a likely Short."""
    try:
        snippet = video["snippet"]
        seconds = parse_duration(video["contentDetails"]["duration"])
        if not seconds or seconds > MAX_SECONDS:
            return None
        if snippet.get("liveBroadcastContent", "none") != "none":
            return None
        stats = video.get("statistics", {})
        return Item(
            key=f"youtube:{video['id']}",
            source="youtube",
            kind=Kind.VIDEO,
            publisher="YouTube",
            title=snippet["title"],
            url=f"https://www.youtube.com/watch?v={video['id']}",
            published_at=snippet["publishedAt"],
            youtube=YouTubeInfo(
                channel=snippet["channelTitle"],
                duration_seconds=seconds,
                view_count=stats.get("viewCount"),
                like_count=stats.get("likeCount"),
            ),
        )
    except (KeyError, ValidationError):
        log.debug("Skipped a YouTube video with missing details")
        return None
