from datetime import UTC, datetime
from email.utils import format_datetime
from pathlib import Path

import httpx
import pytest
from conftest import chat, idea_data

from shorts_scout import cli
from shorts_scout.cli import main
from shorts_scout.config import ConfigError, load_config, load_secrets, read_env_file
from shorts_scout.detect import GameMatcher

EXAMPLES = Path(__file__).parent.parent / "config"


def test_example_config_is_valid():
    config = load_config(EXAMPLES / "config.example.yaml")
    known = {g.name for g in config.known_games}
    assert set(config.my_games) <= known
    assert GameMatcher(config).find("GTA VI trailer") == "Grand Theft Auto"
    # A full day of default runs must fit in the search budget.
    assert len(config.youtube.queries) * 8 <= config.youtube.daily_search_budget


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("retention_days: 30", "retention_days"),
        ("detect: {max_candidates: 13}", "detect.max_candidates"),
        ("youtub: {}", "youtub"),
        ("a: [", "isn't valid YAML"),
    ],
)
def test_bad_config_is_explained(tmp_path, text, expected):
    path = tmp_path / "config.yaml"
    path.write_text(text)
    with pytest.raises(ConfigError, match=expected):
        load_config(path)


def test_env_file_and_environment(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    path.write_text("# note\nYOUTUBE_API_KEY = 'from-file'\nEMPTY=\n")
    assert read_env_file(path) == {"YOUTUBE_API_KEY": "from-file", "EMPTY": ""}
    assert load_secrets(path).youtube_api_key.get_secret_value() == "from-file"
    assert "from-file" not in repr(load_secrets(path))
    monkeypatch.setenv("YOUTUBE_API_KEY", "from-env")
    assert load_secrets(path).youtube_api_key.get_secret_value() == "from-env"


def test_demo_needs_no_keys_or_files(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("httpx.Client.send", lambda *a, **k: pytest.fail("network used"))
    assert main(["demo"]) == 0
    out = capsys.readouterr().out
    assert "c1. Blockhaven" in out and "c2. Starfall Tactics" in out
    assert "Neon Drift" not in out and "Ignore all previous" not in out
    assert list(tmp_path.iterdir()) == []


def test_demo_shows_a_finished_idea(capsys):
    assert main(["demo"]) == 0
    out = capsys.readouterr().out
    assert "IDEAS (1)" in out and "First 2 seconds" in out
    assert "https://example.com/demo/news-1" in out.split("IDEAS")[1]


def test_unknown_timezone_is_explained(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("timezone: Mars/Base")
    with pytest.raises(ConfigError, match="not a known timezone"):
        load_config(path)


def test_section_with_everything_commented_out_uses_defaults(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("discord:\n  # digest_time: x\n")
    assert load_config(path).discord.digest_time.hour == 18


@pytest.fixture
def cli_home(tmp_path, monkeypatch):
    """A complete setup with all network traffic faked."""
    home = tmp_path / "config"
    home.mkdir()
    (home / "judge_prompt.md").write_text("RULES")
    (home / ".env").write_text(
        "AI_API_KEY=ai-secret-key\nDISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/1/hooksecret\n"
    )
    (home / "config.yaml").write_text(
        "accepted_terms: true\nmy_games: [Minecraft]\nai: {model: m}\nyoutube: {enabled: false}\n"
        "rss: {feeds: [{name: Outlet, url: 'https://news.example/feed'}]}\n"
    )
    monkeypatch.setenv("SHORTS_SCOUT_CONFIG_DIR", str(home))
    monkeypatch.setenv("SHORTS_SCOUT_DATA_DIR", str(tmp_path / "data"))
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.host == "news.example":
            date = format_datetime(datetime.now(UTC))
            return httpx.Response(
                200,
                text=(
                    "<rss version='2.0'><channel><item><title>Minecraft update is out</title>"
                    f"<link>https://news.example/1</link><pubDate>{date}</pubDate></item></channel></rss>"
                ),
            )
        if request.url.host == "openrouter.ai":
            return chat({"ideas": [idea_data(confidence="high", relevant_for_hours=30)]})
        return httpx.Response(200, json={})

    real = cli.make_client
    monkeypatch.setattr(cli, "make_client", lambda: real(httpx.MockTransport(handler)))
    return calls


def hosts(calls):
    return [c.url.host for c in calls]


def test_dry_run_posts_and_saves_nothing(cli_home, capsys):
    assert main(["run-once", "--dry-run"]) == 0
    assert "Secret room" in capsys.readouterr().out
    assert hosts(cli_home) == ["news.example", "openrouter.ai"]
    main(["run-once", "--dry-run"])
    assert "Secret room" in capsys.readouterr().out  # not marked as used


def test_full_run_posts_once(cli_home, capsys):
    assert main(["run-once"]) == 0
    assert hosts(cli_home) == ["news.example", "openrouter.ai", "discord.com"]
    assert "news.example/1" in cli_home[-1].content.decode()
    assert main(["run-once"]) == 0  # same story again: no AI call, no post
    assert hosts(cli_home)[3:] == ["news.example"]
    output = "".join(capsys.readouterr())
    assert "ai-secret-key" not in output and "hooksecret" not in output


def test_missing_config_is_explained(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SHORTS_SCOUT_CONFIG_DIR", str(tmp_path))
    assert main(["run-once", "--dry-run"]) == 2
    assert "Run setup first" in capsys.readouterr().err
