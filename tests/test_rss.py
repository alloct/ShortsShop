import httpx
import pytest
from conftest import NOW

from shorts_scout.config import Feed
from shorts_scout.sources.base import SourceError
from shorts_scout.sources.rss import RssSource, parse_feed

FEED = Feed(name="Outlet", url="https://news.example/feed")
RECENT = "Wed, 30 Dec 2026 18:00:00 +0000"


def rss(*entries):
    body = "".join(
        f"<item><title>{title}</title><link>{link}</link>"
        + (f"<pubDate>{date}</pubDate>" if date else "")
        + "</item>"
        for title, link, date in entries
    )
    return f'<?xml version="1.0"?><rss version="2.0"><channel>{body}</channel></rss>'.encode()


def test_keeps_recent_dated_entries_with_safe_links():
    body = rss(
        ("Good &amp;amp; new", "https://news.example/1", RECENT),
        ("Old", "https://news.example/2", "Mon, 21 Dec 2026 18:00:00 +0000"),
        ("Far future", "https://news.example/3", "Fri, 01 Jan 2027 18:00:00 +0000"),
        ("No date", "https://news.example/4", None),
        ("Bad link", "javascript:alert(1)", RECENT),
    )
    items = parse_feed(FEED, body, NOW, 48)
    assert [i.title for i in items] == ["Good & new"]
    assert items[0].published_at.hour == 18


def test_removes_html_and_control_characters():
    body = rss(("<![CDATA[<b>Big</b> \u202enews\u202c]]>", "https://news.example/1", RECENT))
    assert parse_feed(FEED, body, NOW, 48)[0].title == "Big news"


def test_a_web_page_is_not_a_feed():
    with pytest.raises(SourceError, match="doesn't look like"):
        parse_feed(FEED, b"<html><body>Blocked</body></html>", NOW, 48)


def test_empty_feed_is_ok():
    assert parse_feed(FEED, rss(), NOW, 48) == []


def two_feeds():
    return {
        "rss": {
            "feeds": [
                {"name": "Good", "url": "https://good.example/feed"},
                {"name": "Broken", "url": "https://broken.example/feed"},
            ]
        }
    }


def test_one_broken_feed_does_not_stop_the_others(make_ctx):
    def handler(request):
        if request.url.host == "broken.example":
            return httpx.Response(404)
        return httpx.Response(200, content=rss(("Hi", "https://good.example/1", RECENT)))

    result = RssSource().collect(make_ctx(handler, two_feeds()))
    assert len(result.items) == 1
    assert result.messages == ["Broken: HTTP 404"]


def test_all_feeds_broken_is_a_failure(make_ctx):
    with pytest.raises(SourceError, match="Every news feed failed"):
        RssSource().collect(make_ctx(lambda _: httpx.Response(500), two_feeds()))
