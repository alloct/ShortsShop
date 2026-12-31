from pathlib import Path

import pytest
import yaml

from shorts_scout.config import load_config
from shorts_scout.settings_files import save, set_env, set_yaml

EXAMPLE = Path(__file__).parent.parent / "config" / "config.example.yaml"


def test_replaces_values_and_keeps_comments_and_neighbours():
    before = EXAMPLE.read_text(encoding="utf-8")
    text = set_yaml(before, "my_games", ["Rust", 'Odd: "name" #1'])
    text = set_yaml(text, "creator.turnaround_hours", 6)
    text = set_yaml(text, "creator.avoid", [])
    text = set_yaml(text, "discord.quiet_hours", {"start": "23:00", "end": "08:00"})
    text = set_yaml(text, "ai.base_url", "https://x.example/v1")
    expected = yaml.safe_load(before)
    expected["my_games"] = ["Rust", 'Odd: "name" #1']
    expected["creator"] |= {"turnaround_hours": 6, "avoid": []}
    expected["discord"]["quiet_hours"] = {"start": "23:00", "end": "08:00"}
    expected["ai"]["base_url"] = "https://x.example/v1"
    assert yaml.safe_load(text) == expected
    comments = [line for line in before.splitlines() if line.lstrip().startswith("#")]
    assert all(line in text for line in comments)
    assert "turnaround_hours: 6   # how long" in text


def test_setting_twice_changes_nothing_more():
    text = EXAMPLE.read_text(encoding="utf-8")
    once = set_yaml(text, "youtube.queries", ["a", "b"])
    assert set_yaml(once, "youtube.queries", ["a", "b"]) == once


def test_every_setting_in_the_example_can_be_rewritten():
    text = EXAMPLE.read_text(encoding="utf-8")
    original = yaml.safe_load(text)
    for section, values in original.items():
        for key, value in values.items() if isinstance(values, dict) else [(None, values)]:
            path = f"{section}.{key}" if key else section
            assert yaml.safe_load(set_yaml(text, path, value)) == original, path


def test_creates_a_missing_section():
    assert yaml.safe_load(set_yaml("a: 1\n", "b.c", 2)) == {"a": 1, "b": {"c": 2}}


def test_env_values_are_replaced_or_added():
    text = set_env("# note\nA=old\nB=1\n", "A", r"new\1=x")
    assert text == "# note\nA=new\\1=x\nB=1\n"
    assert set_env(text, "C", "3").endswith("B=1\nC=3\n")
    with pytest.raises(ValueError, match="single line"):
        set_env(text, "A", "x\nB=2")


def test_save_replaces_in_one_step(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("old")
    save(path, EXAMPLE.read_text(encoding="utf-8"))
    assert load_config(path).my_games == ["Minecraft", "Fortnite"]
    assert [p.name for p in tmp_path.iterdir()] == ["config.yaml"]
