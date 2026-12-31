import json
import shutil
from pathlib import Path

import httpx
import pytest
from conftest import NOW, json_response

from shorts_scout import cli
from shorts_scout.ai.base import Endpoint
from shorts_scout.checks import list_models
from shorts_scout.config import Config, Secrets, load_config, load_secrets
from shorts_scout.doctor import run_doctor
from shorts_scout.http import make_client
from shorts_scout.setup_wizard import Cancelled, Wizard
from shorts_scout.storage import Storage

EXAMPLES = Path(__file__).parent.parent / "config"
HOOK = "https://discord.com/api/webhooks/1/hook-secret"
MODELS = [
    {
        "id": "paid/one",
        "pricing": {"prompt": "0.1", "completion": "0.1"},
        "supported_parameters": ["structured_outputs"],
    },
    {"id": "free/plain:free", "pricing": {"prompt": "0", "completion": "0"}},
    {
        "id": "free/strict:free",
        "pricing": {"prompt": "0", "completion": "0"},
        "supported_parameters": ["structured_outputs"],
        "expiration_date": "2027-02-01",
    },
    {"id": "draws/only", "architecture": {"output_modalities": ["image"]}},
    {"id": "bad id\x1b[2J"},
]


class World:
    """Every outside service, faked."""

    def __init__(self):
        self.calls, self.bad_keys, self.hook_status = [], set(), 200

    def __call__(self, request):
        self.calls.append(request)
        host, path = request.url.host, request.url.path
        if host == "www.googleapis.com":
            bad = request.headers["X-Goog-Api-Key"] in self.bad_keys
            return json_response({"error": "API_KEY_INVALID"} if bad else {}, 400 if bad else 200)
        if host == "discord.com":
            return json_response({"name": "Hook"}, self.hook_status)
        if path.endswith("/models"):
            return json_response({"data": MODELS})
        if path.endswith("/key"):
            free = {"used": 3, "limit": 50, "remaining": 47}
            return json_response({"data": {"free_model_daily_requests": free}})
        if path.endswith("/chat/completions"):
            text = json.dumps({"ready": True, "word": "hello"})
            return json_response(
                {"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}
            )
        if host == "api.steampowered.com":
            return json_response({"response": {"player_count": 5}})
        if host == "id.twitch.tv":
            return json_response({"message": "invalid client"}, 400)
        return httpx.Response(200, text="<rss version='2.0'><channel></channel></rss>")

    def posts(self):
        return [c for c in self.calls if c.url.host == "discord.com" and c.method == "POST"]


class Person:
    """Answers by matching part of the question. Unlisted questions get Enter."""

    def __init__(self, **answers):
        self.answers = {
            k.replace("_", " "): list(v) if isinstance(v, list) else [v] for k, v in answers.items()
        }
        self.heard, self.asked = [], []

    def say(self, text=""):
        self.heard.append(text)

    def ask(self, question):
        self.asked.append(question)
        assert len(self.asked) < 100, "stuck in a loop"
        for part, replies in self.answers.items():
            if part.lower() in question.lower() and replies:
                return replies.pop(0) if len(replies) > 1 else replies[0]
        return ""

    ask_secret = ask


@pytest.fixture
def folder(tmp_path):
    home = tmp_path / "config"
    home.mkdir()
    for name in ("config.example.yaml", ".env.example", "judge_prompt.md"):
        shutil.copy(EXAMPLES / name, home)
    return home


@pytest.fixture
def wizard(folder):
    opened = []

    def build(world, person):
        storage, client = Storage(":memory:"), make_client(httpx.MockTransport(world))
        opened.extend([storage, client])
        return Wizard(folder, storage, client, person)

    yield build
    for thing in opened:
        thing.close()


def answers(**changes):
    return {
        "do_you_agree": "y",
        "which_games": "minecraft, CS2, My Indie",
        "paste_it_here": ["yt-key-123", HOOK],
        "paste_the_key": "ai-key-123",
        "type_a_number,": "1",
        "share_youtube": "n",
    } | changes


def test_full_setup_writes_working_files(wizard, folder):
    world, person = World(), Person(**answers())
    wizard(world, person).run()
    config = load_config(folder / "config.yaml")
    assert config.accepted_terms
    assert config.my_games == ["Minecraft", "Counter-Strike 2", "My Indie"]
    assert config.youtube.queries[:3] == ["minecraft", "counter-strike 2", "my indie"]
    assert config.ai.model == "free/strict:free"  # the only free one with structured output
    assert config.ai.share_youtube_with_ai is False
    secrets = load_secrets(folder / ".env")
    assert sorted(secrets.values()) == sorted(["yt-key-123", "ai-key-123", HOOK])
    assert len(world.posts()) == 1
    heard = "\n".join(person.heard)
    assert "using strict JSON schema" in heard and "retires 2027-02-01" in heard
    assert "# The games you make Shorts about." in (folder / "config.yaml").read_text("utf-8")


def test_terms_must_be_accepted(wizard, folder):
    world = World()
    with pytest.raises(Cancelled):
        wizard(world, Person(do_you_agree="n")).run()
    assert not (folder / "config.yaml").exists() and world.calls == []


def test_stopping_midway_saves_nothing(wizard, folder):
    person = Person(**answers())
    real = person.ask

    def ask(question):
        if "timezone" in question:
            raise KeyboardInterrupt
        return real(question)

    person.ask = ask
    with pytest.raises(KeyboardInterrupt):
        wizard(World(), person).run()
    assert not (folder / "config.yaml").exists() and not (folder / ".env").exists()


def test_bad_key_can_be_retried(wizard, folder):
    world = World()
    world.bad_keys = {"wrong-key"}
    person = Person(**answers(paste_it_here=["wrong-key", "yt-key-123", HOOK]))
    wizard(world, person).run()
    assert any("rejected the API key" in line for line in person.heard)
    assert load_secrets(folder / ".env").youtube_api_key.get_secret_value() == "yt-key-123"


def test_running_again_keeps_everything(wizard, folder):
    wizard(World(), Person(**answers())).run()
    before = load_config(folder / "config.yaml"), (folder / ".env").read_text("utf-8")
    again = Person(do_you_agree="y", share_youtube="n")
    wizard(World(), again).run()
    after = load_config(folder / "config.yaml"), (folder / ".env").read_text("utf-8")
    assert before == after


def test_local_model_needs_no_key(wizard, folder):
    person = Person(**answers(which_one="ollama", type_the_exact="x"))
    wizard(World(), person).run()
    assert load_config(folder / "config.yaml").ai.preset == "ollama"
    assert load_secrets(folder / ".env").ai_api_key is None
    assert not any("Paste the key" in q for q in person.asked)


def test_bad_twitch_details_leave_it_off(wizard, folder):
    person = Person(**answers(set_up_twitch="y", client_id="abc", client_secret="def-secret"))
    wizard(World(), person).run()
    assert load_config(folder / "config.yaml").twitch.enabled is False
    assert "def-secret" not in (folder / ".env").read_text("utf-8")


def test_model_list_ignores_unusable_entries():
    client = make_client(httpx.MockTransport(World()))
    models = list_models(client, Endpoint("openai_compatible", "https://x.example/v1", ("m",)))
    assert [m.id for m in models] == ["paid/one", "free/plain:free", "free/strict:free"]
    assert [m.free for m in models] == [False, True, True]


# Doctor

GOOD = {
    "ai": {"model": "m"},
    "rss": {"feeds": [{"name": "Outlet", "url": "https://news.example/feed"}]},
    "known_games": [{"name": "Rust", "steam_appid": 1}],
}
KEYS = {"youtube_api_key": "yt-key-123", "ai_api_key": "ai-key-123", "discord_webhook_url": HOOK}


def doctor(world, config=None, keys=None):
    lines = []
    storage, client = Storage(":memory:"), make_client(httpx.MockTransport(world))
    problems = run_doctor(
        Config.model_validate(GOOD | (config or {})),
        Secrets(**(KEYS if keys is None else keys)),
        storage,
        client,
        NOW,
        lines.append,
    )
    storage.close()
    client.close()
    return problems, "\n".join(lines)


def test_doctor_all_good_and_posts_nothing():
    world = World()
    problems, text = doctor(world)
    assert problems == 0 and "Everything works." in text
    assert "m returned valid output using strict JSON schema" in text
    assert "47 of 50 free-model requests left today" in text
    assert world.posts() == []
    assert not any(c.url.path.endswith("/search") for c in world.calls)


def test_doctor_explains_each_problem():
    world = World()
    world.bad_keys, world.hook_status = {"yt-key-123"}, 404
    problems, text = doctor(world)
    assert problems == 2
    assert "rejected the API key" in text and "Create a new one" in text
    assert "hook-secret" not in text


def test_doctor_with_nothing_filled_in():
    problems, text = doctor(World(), {"ai": {}}, keys={})
    assert problems == 3
    for words in ("YOUTUBE_API_KEY", "No AI model", "DISCORD_WEBHOOK_URL"):
        assert words in text


def test_doctor_warns_when_queries_exceed_the_budget():
    _, text = doctor(World(), {"youtube": {"queries": list("abcdefghijk")}})
    assert "need 88 a day" in text


def test_terms_block_everything_until_accepted(folder, tmp_path, monkeypatch, capsys):
    shutil.copy(folder / "config.example.yaml", folder / "config.yaml")
    monkeypatch.setenv("SHORTS_SCOUT_CONFIG_DIR", str(folder))
    monkeypatch.setenv("SHORTS_SCOUT_DATA_DIR", str(tmp_path / "data"))
    for command in (["run"], ["run-once", "--dry-run"], ["doctor"]):
        assert cli.main(command) == 2
        assert "Terms of Service" in capsys.readouterr().err
