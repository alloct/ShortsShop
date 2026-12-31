"""Groups, ranks and de-duplicates items in plain code. No AI here.

YouTube items are linked to other sources by game name only. Their figures, order and dates
never affect a score.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime, timedelta

from shorts_scout.config import Config, Game
from shorts_scout.models import Candidate, Item, Kind, LocalNote

SAME_STORY = 0.5  # share of words two headlines must have in common
FRESH = timedelta(hours=12)
MAX_ITEMS = 6

_STOPWORDS = frozenset(
    "a an and are as at be by for from has have how in is it its new now of on or out s t "
    "that the this to was what when who why will with you your game games".split()
)


def words(title: str) -> frozenset[str]:
    return frozenset(re.findall(r"\w+", title.lower())) - _STOPWORDS


def similar(a: frozenset[str], b: frozenset[str]) -> bool:
    if min(len(a), len(b)) < 3:
        return a == b and bool(a)
    return len(a & b) / len(a | b) >= SAME_STORY


class GameMatcher:
    def __init__(self, config: Config):
        games = {g.name.lower(): g for g in config.known_games}
        for name in config.my_games:
            games.setdefault(name.lower(), Game(name=name))
        terms = {
            term.lower(): game.name
            for game in games.values()
            for term in (game.name, *game.aliases)
        }
        self._names = terms
        # Longest first, so "Overwatch 2" wins over "Overwatch".
        options = "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True))
        self._pattern = re.compile(rf"(?<!\w)(?:{options})(?!\w)", re.I) if options else None
        self.mine = {self._names.get(n.lower(), n) for n in config.my_games}

    def find(self, title: str) -> str | None:
        """The game named in a title. Prefers one of the user's own games."""
        if not self._pattern:
            return None
        found = [self._names[m.lower()] for m in self._pattern.findall(title)]
        return next((g for g in found if g in self.mine), found[0] if found else None)


def deduplicate(items: list[Item], sent: dict[str, str], matcher: GameMatcher) -> list[Item]:
    """Drop repeats within this run and anything already sent recently."""
    not_stories = ("youtube:", "steam:players:")
    sent_stories = [
        (matcher.find(title), words(title))
        for key, title in sent.items()
        if not key.startswith(not_stories)
    ]
    seen_keys = set(sent)
    seen_titles: set[tuple[str, str]] = set()
    kept = []
    for item in items:
        same_title = (item.publisher, item.title.lower())
        if item.key in seen_keys or (item.is_story and same_title in seen_titles):
            continue
        # Another outlet covering a story that was already sent is still a repeat.
        # The game must match too: "Rust: winter sale" isn't a repeat of "Palworld: winter sale".
        game = item.game or matcher.find(item.title)
        if item.is_story and any(
            game == sent_game and similar(words(item.title), story)
            for sent_game, story in sent_stories
        ):
            continue
        seen_keys.add(item.key)
        seen_titles.add(same_title)
        kept.append(item)
    return kept


def group(items: list[Item], matcher: GameMatcher) -> list[tuple[str | None, list[Item]]]:
    by_game: dict[str, list[Item]] = {}
    stories: list[tuple[frozenset[str], list[Item]]] = []
    for item in items:
        game = item.game or matcher.find(item.title)
        if game:
            by_game.setdefault(game, []).append(item)
        elif item.source == "youtube":
            stories.append((frozenset(), [item]))  # never merged with other data
        else:
            title = words(item.title)
            match = next((members for w, members in stories if similar(title, w)), None)
            if match is not None:
                match.append(item)
            else:
                stories.append((title, [item]))
    return [*by_game.items(), *((None, members) for _, members in stories)]


def pick_items(items: list[Item]) -> list[Item]:
    """Player counts, then newest news, then videos.

    One item from every publisher comes before a second from any of them.
    """
    news = sorted((i for i in items if i.is_story), key=lambda i: i.published_at, reverse=True)
    ordered = (
        [i for i in items if i.kind is Kind.PLAYERS]
        + news
        + [i for i in items if i.kind is Kind.VIDEO]
    )
    firsts, extras, publishers = [], [], set()
    for item in ordered:
        (extras if item.publisher in publishers else firsts).append(item)
        publishers.add(item.publisher)
    return (firsts + extras)[:MAX_ITEMS]


def find_candidates(
    items: list[Item],
    sent: dict[str, str],
    config: Config,
    now: datetime,
    notes: Sequence[LocalNote] = (),
) -> list[Candidate]:
    matcher = GameMatcher(config)
    notes_by_game = {n.game: n for n in notes}
    ranked = []
    for game, members in group(deduplicate(items, sent, matcher), matcher):
        score, reasons = 0, []
        if game in matcher.mine:
            score += 3
            reasons.append("one of your games")
        publishers = sorted({i.publisher for i in members})
        if len(publishers) > 1:
            score += min(2 * (len(publishers) - 1), 4)
            reasons.append(f"{len(publishers)} independent sources: {', '.join(publishers)}")
        if any(i.kind is Kind.PLAYERS for i in members):
            score += 3
            reasons.append("unusual rise in Steam players")
        note = notes_by_game.get(game)
        if note and note.boost:
            score += note.boost
            reasons.append("busy on Twitch")
        news_dates = [i.published_at for i in members if i.is_story]
        newest = max(news_dates, default=None)
        if newest and now - newest <= FRESH:
            score += 1
            reasons.append("news in the last 12 hours")
        if score < config.detect.min_score:
            continue
        chosen = pick_items(members)
        label = game or chosen[0].title
        order = (-score, -(newest.timestamp() if newest else 0), label)
        ranked.append((order, game, label, score, reasons, chosen, note.lines if note else []))
    ranked.sort(key=lambda r: r[0])
    return [
        Candidate(
            id=f"c{n}",
            label=label,
            game=game,
            score=score,
            reasons=reasons,
            items=chosen,
            local_notes=local,
        )
        for n, (_, game, label, score, reasons, chosen, local) in enumerate(
            ranked[: config.detect.max_candidates], start=1
        )
    ]
