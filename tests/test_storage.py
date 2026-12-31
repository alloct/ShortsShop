from datetime import UTC, datetime, timedelta

from conftest import NOW, news, ready, video

from shorts_scout.storage import Storage


def test_quota_stops_at_limit_and_survives_restart(tmp_path):
    path = tmp_path / "q.db"
    first = Storage(path)
    assert all(first.take_quota("s", 3, NOW) for _ in range(2))
    first.close()
    second = Storage(path)
    assert second.take_quota("s", 3, NOW)
    assert not second.take_quota("s", 3, NOW)
    assert second.quota_used("s", NOW) == 3
    second.close()


def test_zero_budget_allows_nothing():
    assert not Storage(":memory:").take_quota("s", 0, NOW)


def test_quota_resets_at_midnight_pacific_not_utc():
    store = Storage(":memory:")
    before = datetime(2026, 12, 31, 7, 59, tzinfo=UTC)  # 23:59 in Los Angeles
    assert store.take_quota("s", 1, before)
    assert not store.take_quota("s", 1, datetime(2026, 12, 31, 0, 1, tzinfo=UTC))
    assert not store.take_quota("s", 1, before)
    assert store.take_quota("s", 1, before + timedelta(minutes=2))


def test_quota_reset_follows_daylight_saving():
    store = Storage(":memory:")
    assert store.take_quota("s", 1, datetime(2026, 7, 1, 6, 59, tzinfo=UTC))
    assert store.take_quota("s", 1, datetime(2026, 7, 1, 7, 1, tzinfo=UTC))


def test_purge_removes_old_data_from_every_table_and_the_file(tmp_path):
    path = tmp_path / "p.db"
    store = Storage(path)
    old = NOW - timedelta(days=29)
    store.save_items([video("old", title="OLDTITLEMARKER")], old)
    store.queue_idea(ready([video("old", title="OLDTITLEMARKER")], created_at=old), False)
    store.save_items([news("fresh story")], NOW - timedelta(days=27))
    assert store.purge(NOW, 28) == 1
    assert store.db.execute("SELECT source FROM items").fetchall() == [("rss",)]
    assert store.sent_since(NOW - timedelta(days=99)) == {}
    assert store.waiting_ideas(urgent=False) == []
    store.close()
    assert b"OLDTITLEMARKER" not in path.read_bytes()


def test_refetching_refreshes_the_stored_copy():
    store = Storage(":memory:")
    store.save_items([video("a", views="1")], NOW - timedelta(days=20))
    store.save_items([video("a", views="2")], NOW)
    assert store.purge(NOW + timedelta(days=10), 28) == 0
    [(data,)] = store.db.execute("SELECT data FROM items").fetchall()
    assert '"view_count":"2"' in data
