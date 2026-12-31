from datetime import UTC, datetime, time, timedelta

import pytest
from conftest import news, ready

from shorts_scout.config import Config, QuietHours
from shorts_scout.deliver import deliver, in_quiet_hours, record
from shorts_scout.discord import DiscordError
from shorts_scout.models import RunResult, SourceReport
from shorts_scout.scheduler import Patient, run_due, tick
from shorts_scout.storage import Storage

# New York is 5 hours behind UTC in winter. The digest is at 18:00 local, so 23:00 UTC.
CONFIG = Config.model_validate({"timezone": "America/New_York"})
QUIET = CONFIG.model_copy(
    update={
        "discord": CONFIG.discord.model_copy(
            update={"quiet_hours": QuietHours(start=time(23), end=time(8))}
        )
    }
)


def at(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=UTC)


class FakeDiscord:
    def __init__(self, fail_after=None):
        self.posts, self.fail_after = [], fail_after

    def post(self, *, content="", embed=None):
        if self.fail_after is not None and len(self.posts) >= self.fail_after:
            raise DiscordError("down")
        self.posts.append((content, embed and embed["title"]))


@pytest.fixture
def store():
    storage = Storage(":memory:")
    yield storage
    storage.close()


def save(store, config, now, **changes):
    result = RunResult(
        started_at=now, reports=[], candidates=[], ideas=[ready(created_at=now, **changes)]
    )
    record(result, config, store)


def test_urgent_ideas_go_out_at_once(store):
    save(store, CONFIG, at(10, 15), confidence="high", relevant_for_hours=30)
    discord = FakeDiscord()
    assert deliver(CONFIG, store, discord, at(10, 15)) == 1
    assert deliver(CONFIG, store, discord, at(10, 15, 1)) == 0  # only once


def test_other_ideas_wait_for_one_digest_a_day(store):
    discord = FakeDiscord()
    save(store, CONFIG, at(10, 15), title="A", relevant_for_hours=72)
    save(store, CONFIG, at(10, 18), title="B", confidence="high", relevant_for_hours=72)
    assert deliver(CONFIG, store, discord, at(10, 22, 59)) == 0
    assert deliver(CONFIG, store, discord, at(10, 23, 0)) == 2
    assert discord.posts == [("**Daily digest: 2 ideas**", "A"), ("", "B")]
    save(store, CONFIG, at(11, 0), title="C", relevant_for_hours=72)
    assert deliver(CONFIG, store, discord, at(11, 0, 5)) == 0
    assert deliver(CONFIG, store, discord, at(11, 23, 0)) == 1


def test_empty_digest_posts_nothing(store):
    discord = FakeDiscord()
    deliver(CONFIG, store, discord, at(10, 15))
    deliver(CONFIG, store, discord, at(10, 23))
    assert discord.posts == []


def test_quiet_hours_hold_everything_then_release(store):
    save(store, QUIET, at(11, 5), confidence="high", relevant_for_hours=30)  # midnight local
    discord = FakeDiscord()
    assert deliver(QUIET, store, discord, at(11, 5)) == 0
    assert deliver(QUIET, store, discord, at(11, 13)) == 1  # 08:00 local


def test_expired_ideas_are_dropped(store):
    save(store, CONFIG, at(10, 15), relevant_for_hours=5)
    discord = FakeDiscord()
    deliver(CONFIG, store, discord, at(10, 23))
    assert discord.posts == []


def test_failed_posts_are_kept_without_repeating_sent_ones(store):
    deliver(CONFIG, store, FakeDiscord(), at(10, 14))
    for title in ("A", "B"):
        save(store, CONFIG, at(10, 15), title=title)
    with pytest.raises(DiscordError):
        deliver(CONFIG, store, FakeDiscord(fail_after=1), at(10, 23))
    discord = FakeDiscord()
    deliver(CONFIG, store, discord, at(10, 23, 1))
    assert [title for _, title in discord.posts] == ["B"]


def test_queued_stories_are_not_suggested_again(store):
    save(store, CONFIG, at(10, 15))
    assert news("Minecraft update").key in store.sent_since(at(10, 0))


@pytest.mark.parametrize(
    ("start", "end", "now", "quiet"),
    [(23, 8, 23, True), (23, 8, 7, True), (23, 8, 8, False), (9, 17, 12, True), (9, 9, 9, False)],
)
def test_quiet_hours_window(start, end, now, quiet):
    assert in_quiet_hours(QuietHours(start=time(start), end=time(end)), time(now)) is quiet


def test_one_alert_per_lasting_problem(store):
    discord = FakeDiscord()

    def run(ok, ai_ok=None):
        report = SourceReport(name="youtube", ok=ok, messages=[] if ok else ["Bad key."])
        result = RunResult(started_at=at(10, 15), reports=[report], candidates=[], ai_ok=ai_ok)
        record(result, CONFIG, store)
        deliver(CONFIG, store, discord, at(10, 15))

    for _ in range(2):
        run(False)
    assert discord.posts == []
    for _ in range(4):
        run(False)
    assert len(discord.posts) == 1
    assert "YouTube failed 3 runs in a row. Bad key." in discord.posts[0][0]
    run(True)
    for _ in range(3):
        run(False, ai_ok=False)
    assert len(discord.posts) == 3  # YouTube broke again, and now the AI too


def test_schedule_survives_restarts_and_crashes(store):
    runs, posts = [], []

    def broken(now):
        runs.append(now)
        raise RuntimeError("boom")

    start = at(10, 0)
    for minutes in (0, 1, 179, 180):
        tick(store, 3, start + timedelta(minutes=minutes), broken, posts.append)
    assert len(runs) == 2 and len(posts) == 4
    assert run_due(store, 3, start) is True  # the clock went backwards


def test_a_dead_webhook_is_tried_less_and_less_often():
    tries, broken = [], True

    def post(now):
        tries.append(now)
        if broken:
            raise DiscordError("gone")

    patient, start = Patient(post), at(10, 0)
    for minute in range(24 * 60):
        patient(start + timedelta(minutes=minute))
    assert len(tries) < 35
    assert tries[1] - tries[0] == timedelta(minutes=1)
    assert tries[-1] - tries[-2] == timedelta(minutes=60)
    broken = False
    patient(start + timedelta(days=2))
    patient(start + timedelta(days=2, minutes=1))
    assert tries[-1] - tries[-2] == timedelta(minutes=1)  # back to normal


def test_a_run_someone_started_posts_everything_now(store):
    save(store, QUIET, at(11, 4), title="Waiting", relevant_for_hours=72)
    save(store, QUIET, at(11, 5), title="New", relevant_for_hours=72)
    discord = FakeDiscord()
    assert deliver(QUIET, store, discord, at(11, 5)) == 0  # quiet hours, no digest due
    assert deliver(QUIET, store, discord, at(11, 5), everything=True) == 2
    assert deliver(QUIET, store, discord, at(11, 23)) == 0  # not repeated in the digest
