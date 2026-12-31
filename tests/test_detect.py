from conftest import NOW, news, video

from shorts_scout.config import Config
from shorts_scout.detect import GameMatcher, find_candidates

CONFIG = Config.model_validate(
    {
        "my_games": ["Minecraft"],
        "known_games": [
            {"name": "Minecraft"},
            {"name": "Overwatch"},
            {"name": "Grand Theft Auto", "aliases": ["GTA", "GTA 6"]},
        ],
    }
)


def find(items, sent=None, config=CONFIG):
    return find_candidates(items, sent or {}, config, NOW)


def test_game_matching_uses_whole_words_and_aliases():
    matcher = GameMatcher(CONFIG)
    assert matcher.find("gta 6 trailer") == "Grand Theft Auto"
    assert matcher.find("Regtafied things") is None
    assert matcher.find("Overwatch map rebuilt in MINECRAFT") == "Minecraft"  # yours wins
    assert GameMatcher(Config()).find("anything") is None


def test_ranks_your_games_and_agreement_first():
    result = find(
        [
            news("Overwatch hero revealed"),
            news("Overwatch gets a new hero", "Outlet B"),
            video(title="Minecraft trick"),
            news("Minecraft update is out"),
            news("Lonely story about nothing much"),
        ]
    )
    assert [(c.id, c.label) for c in result] == [("c1", "Minecraft"), ("c2", "Overwatch")]


def test_same_story_without_a_known_game_is_grouped():
    result = find(
        [
            news("Studio Foo announces surprise racing sequel"),
            news("Studio Foo announces surprise racing sequel today", "Outlet B"),
        ]
    )
    assert len(result) == 1
    assert len(result[0].items) == 2


def test_two_headlines_from_one_outlet_are_not_agreement():
    assert find([news("Overwatch hero revealed"), news("Overwatch map revealed")]) == []


def test_youtube_figures_never_change_the_result():
    low = find([video("a", views="1"), news("Minecraft update")])
    high = find([video("a", views="999999999"), news("Minecraft update")])
    assert [(c.label, c.score, c.reasons) for c in low] == [
        (c.label, c.score, c.reasons) for c in high
    ]


def test_youtube_without_a_shared_game_is_never_merged():
    title = "Studio Foo announces surprise racing sequel"
    assert find([video(title=title), news(title)]) == []


def test_removes_repeats_within_a_run():
    story = news("Minecraft update", key="rss:same")
    [candidate] = find([story, story, news("Minecraft update", key="rss:other-link")])
    assert len(candidate.items) == 1


def test_removes_recently_sent_items_and_rewrites():
    sent = {"rss:1": "Minecraft update adds underwater cities today", "youtube:v1": "x"}
    items = [
        news("Anything", key="rss:1"),
        video("v1"),
        news("Minecraft update adds underwater cities", "Outlet B"),
    ]
    assert find(items, sent) == []


def test_never_more_than_twelve_candidates():
    names = [f"Zgame{n}" for n in range(30)]
    config = Config(my_games=names)
    result = find([news(f"{n} news") for n in names], config=config)
    assert len(result) == 12


def test_nothing_good_gives_nothing():
    assert find([]) == []
    assert find([news("A quiet day")]) == []
