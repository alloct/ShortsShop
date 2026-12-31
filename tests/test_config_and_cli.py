from pathlib import Path

import pytest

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


def test_missing_config_is_explained(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SHORTS_SCOUT_CONFIG_DIR", str(tmp_path))
    assert main(["run-once", "--dry-run"]) == 2
    assert "Copy config.example.yaml" in capsys.readouterr().err
