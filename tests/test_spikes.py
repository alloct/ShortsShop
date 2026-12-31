import math
import random
from datetime import UTC, datetime, timedelta

from shorts_scout.config import SpikeSettings
from shorts_scout.spikes import find_spike

START = datetime(2026, 11, 1, tzinfo=UTC)
SETTINGS = SpikeSettings()


def daily(days, players, hour=0):
    return [(START + timedelta(days=d, hours=hour), players) for d in range(days)]


def test_cold_start_never_flags():
    for days in range(5):
        now = START + timedelta(days=days)
        assert find_spike(daily(days, 1000), 10**7, now, SETTINGS) is None


def test_flags_once_there_is_enough_history():
    now = START + timedelta(days=5)
    assert find_spike(daily(5, 10_000), 15_000, now, SETTINGS) == 10_000
    assert find_spike(daily(5, 10_000), 14_999, now, SETTINGS) is None


def test_many_readings_in_one_day_are_still_one_day():
    history = [(START + timedelta(minutes=m), 1000) for m in range(100)]
    assert find_spike(history, 10**6, START + timedelta(days=1), SETTINGS) is None


def test_only_compares_the_same_time_of_day():
    quiet_mornings = daily(10, 1_000, hour=6)
    busy_evenings = daily(10, 20_000, hour=20)
    evening = START + timedelta(days=10, hours=20)
    assert find_spike(quiet_mornings, 20_000, evening, SETTINGS) is None  # no evening history
    assert find_spike(quiet_mornings + busy_evenings, 21_000, evening, SETTINGS) is None


def test_works_across_midnight():
    history = daily(6, 10_000, hour=23)
    assert find_spike(history, 30_000, START + timedelta(days=6, hours=0.5), SETTINGS) == 10_000


def test_small_games_need_a_real_crowd():
    now = START + timedelta(days=6)
    assert find_spike(daily(6, 20), 200, now, SETTINGS) is None


def test_games_that_swing_a_lot_need_a_bigger_rise():
    history = [(START + timedelta(days=d), 10_000 + 6_000 * (-1) ** d) for d in range(8)]
    now = START + timedelta(days=8)
    assert find_spike(history, 20_000, now, SETTINGS) is None
    assert find_spike(history, 60_000, now, SETTINGS)


def simulate(event=None):
    """28 days of 3-hourly readings: daily rhythm, busier weekends, noise and an outage."""
    rng = random.Random(7)  # noqa: S311
    history, flagged = [], []
    for step in range(28 * 8):
        now = START + timedelta(hours=3 * step, minutes=rng.randint(0, 20))
        rhythm = 1 + 0.35 * math.sin(2 * math.pi * (now.hour - 13) / 24)
        weekend = 1.25 if now.weekday() >= 5 else 1
        players = int(40_000 * rhythm * weekend * rng.uniform(0.93, 1.07))
        if step == 60:
            players = 900  # weekly maintenance
        if event and event[0] <= step < event[1]:
            players = int(players * 2.2)
        if find_spike(history, players, now, SETTINGS):
            flagged.append(step)
        history.append((now, players))
    return flagged


def test_a_normal_month_has_no_false_spikes():
    assert simulate() == []


def test_a_big_update_is_caught_from_its_first_reading_and_not_after():
    assert simulate(event=(120, 128)) == list(range(120, 128))
