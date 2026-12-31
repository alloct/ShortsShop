"""Gaming news from publisher RSS and Atom feeds. Keeps headlines and links only."""

from __future__ import annotations

import calendar
import html
import re
from datetime import UTC, datetime, timedelta

import feedparser
from pydantic import ValidationError

from shorts_scout.config import Config, Feed
from shorts_scout.http import FetchError, fetch
from shorts_scout.models import Item
from shorts_scout.sources.base import Collected, Context, SourceError


class RssSource:
    name = "rss"

    def enabled(self, config: Config) -> bool:
        return config.rss.enabled and bool(config.rss.feeds)

    def collect(self, ctx: Context) -> Collected:
        result = Collected()
        feeds = ctx.config.rss.feeds
        for feed in feeds:
            try:
                body = fetch(ctx.client, feed.url, label=feed.name, attempts=2)
                result.items += parse_feed(feed, body, ctx.now, ctx.config.rss.max_age_hours)
            except (FetchError, SourceError) as exc:
                result.messages.append(str(exc))
        if len(result.messages) == len(feeds):
            raise SourceError("Every news feed failed. " + "; ".join(result.messages))
        return result


def parse_feed(feed: Feed, body: bytes, now: datetime, max_age_hours: int) -> list[Item]:
    parsed = feedparser.parse(body)
    if not parsed.entries and (parsed.bozo or not parsed.version):
        raise SourceError(f"{feed.name}: this doesn't look like an RSS feed")
    items = []
    for entry in parsed.entries:
        when = entry.get("published_parsed") or entry.get("updated_parsed")
        if not when:
            continue  # without a date we can't tell if it's timely
        published = datetime.fromtimestamp(calendar.timegm(when), UTC)
        if published < now - timedelta(hours=max_age_hours) or published > now + timedelta(hours=1):
            continue
        link = entry.get("link", "")
        try:
            items.append(
                Item(
                    key=f"rss:{link}",
                    source="rss",
                    publisher=feed.name,
                    title=html.unescape(re.sub(r"<[^>]+>", "", entry.get("title", ""))),
                    url=link,
                    published_at=published,
                )
            )
        except ValidationError:
            continue  # no usable title or link
    return items
