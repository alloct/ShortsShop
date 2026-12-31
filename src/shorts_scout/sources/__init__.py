"""Source plugins. To add one, write a class like those here and list it below."""

from shorts_scout.sources.base import Source
from shorts_scout.sources.rss import RssSource
from shorts_scout.sources.youtube import YouTubeSource

ALL_SOURCES: list[Source] = [YouTubeSource(), RssSource()]
