"""Interactive setup. Tests each key, then writes .env and config.yaml at the very end."""

from __future__ import annotations

import getpass
import re
from collections.abc import Callable
from datetime import UTC, datetime, time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import yaml

from shorts_scout import checks
from shorts_scout.ai.presets import PRESETS, resolve
from shorts_scout.config import (
    AISettings,
    Config,
    ConfigError,
    load_config,
    load_secrets,
)
from shorts_scout.discord import Discord, DiscordError, webhook_url
from shorts_scout.logs import hide, redact
from shorts_scout.settings_files import save, set_env, set_yaml
from shorts_scout.sources.base import Context
from shorts_scout.storage import Storage

PRESET_NOTES = {
    "openrouter": "many models with one key, some free (recommended)",
    "gemini": "Google's models",
    "openai": "OpenAI's models",
    "groq": "fast open models",
    "mistral": "Mistral's models",
    "deepseek": "DeepSeek's models",
    "anthropic": "Claude models",
    "ollama": "runs on your own computer, no key",
    "lmstudio": "runs on your own computer, no key",
    "custom": "any other OpenAI-compatible service",
}
KEY_PAGES = {
    "openrouter": "https://openrouter.ai/settings/keys",
    "gemini": "https://aistudio.google.com/apikey",
    "openai": "https://platform.openai.com/api-keys",
    "groq": "https://console.groq.com/keys",
    "mistral": "https://console.mistral.ai/api-keys",
    "deepseek": "https://platform.deepseek.com/api_keys",
    "anthropic": "https://platform.claude.com/settings/keys",
}
SHOWN = 15


class Cancelled(Exception):
    """The user stopped before the end. Nothing is written."""


class Terminal:
    """All input and output, so tests can stand in for a person."""

    def say(self, text: str = "") -> None:
        print(redact(text))

    def ask(self, question: str) -> str:
        return input(f"{question} ").strip()

    def ask_secret(self, question: str) -> str:
        return getpass.getpass(f"{question} (nothing appears as you paste) ").strip()


class Wizard:
    def __init__(
        self, folder: Path, storage: Storage, client: httpx.Client, terminal: Terminal | None = None
    ):
        self.folder, self.storage, self.client = folder, storage, client
        self.t = terminal or Terminal()
        example = folder / "config.example.yaml"
        self.config_path, self.env_path = folder / "config.yaml", folder / ".env"
        base = self.config_path if self.config_path.exists() else example
        self.config = load_config(base)  # a broken file is reported before any questions
        self.yaml = base.read_text(encoding="utf-8")
        env_example = folder / ".env.example"
        env_base = self.env_path if self.env_path.exists() else env_example
        self.env = env_base.read_text(encoding="utf-8-sig") if env_base.exists() else ""
        self.secrets = load_secrets(self.env_path)
        hide(*self.secrets.values())

    # Small helpers

    def text(self, question: str, default: str = "") -> str:
        shown = f"{question} [{default}]" if default else question
        return self.t.ask(shown) or default

    def yes(self, question: str, default: bool | None = None) -> bool:
        hint = {True: "[Y/n]", False: "[y/N]", None: "[y/n]"}[default]
        while True:
            answer = self.t.ask(f"{question} {hint}").lower()
            if not answer and default is not None:
                return default
            if answer in ("y", "yes"):
                return True
            if answer in ("n", "no"):
                return False
            self.t.say("Please type y or n.")

    def many(self, question: str, default: list[str]) -> list[str]:
        answer = self.text(f"{question} (separate with commas)", ", ".join(default))
        return [part.strip() for part in answer.split(",") if part.strip()]

    def set(self, path: str, value: Any) -> None:
        self.yaml = set_yaml(self.yaml, path, value)

    def secret(self, name: str, value: str) -> None:
        hide(value)
        self.env = set_env(self.env, name, value)
        self.secrets = checks.with_secret(self.secrets, **{name.lower(): value})

    def attempt(self, test: Callable[[], str]) -> bool:
        self.t.say("Testing...")
        try:
            self.t.say(f"OK: {test()}")
        except (checks.CheckFailed, ConfigError, DiscordError) as exc:
            self.t.say(f"That didn't work: {exc}")
            return False
        return True

    def heading(self, text: str) -> None:
        self.t.say(f"\n--- {text} ---")

    def keep_existing(self, name: str) -> str | None:
        current = getattr(self.secrets, name.lower())
        if current and self.yes(f"You already have {name}. Keep it?", True):
            return current.get_secret_value()
        return None

    def key(self, name: str, test: Callable[[str], str]) -> bool:
        """Ask for a key until it works or the user skips it. Returns True if one was saved."""
        value = self.keep_existing(name)
        while True:
            value = value or self.t.ask_secret("Paste it here, or press Enter to skip:")
            if not value:
                return False
            hide(value)
            if self.attempt(lambda value=value: test(value)) or self.yes("Use it anyway?", False):
                self.secret(name, value)
                return True
            value = ""

    # Steps

    def run(self) -> None:
        self.t.say("Welcome to shorts-scout setup. It takes about 10 minutes.")
        self.t.say("Press Enter to accept a [suggestion]. Press Ctrl+C to stop without saving.")
        self.agree()
        self.creator()
        self.schedule()
        self.youtube()
        self.ai()
        self.sharing()
        self.discord()
        self.twitch()
        self.write()

    def agree(self) -> None:
        self.heading("Terms and privacy")
        self.t.say(
            "shorts-scout runs on your computer with your own keys. It uses YouTube API Services.\n"
            "- YouTube Terms of Service: https://www.youtube.com/t/terms\n"
            "- Google Privacy Policy: https://policies.google.com/privacy\n"
            "- This app's privacy policy: PRIVACY.md, in the folder you downloaded\n"
            "In short: news headlines and your creator profile go to the AI service you choose,\n"
            "and finished ideas go to your Discord. Collected data is deleted within 30 days."
        )
        if not self.yes("Do you agree to the YouTube terms and this app's privacy policy?"):
            raise Cancelled("You need to agree to use the app. Nothing was saved.")
        self.set("accepted_terms", True)

    def creator(self) -> None:
        self.heading("You and your games")
        c = self.config.creator
        known = {g.name.lower(): g.name for g in self.config.known_games}
        known |= {a.lower(): g.name for g in self.config.known_games for a in g.aliases}
        games = self.many("Which games do you make Shorts about?", self.config.my_games)
        games = list(dict.fromkeys(known.get(g.lower(), g) for g in games))
        self.set("my_games", games)
        if games != self.config.my_games:
            queries = [g.lower() for g in games[:6]]
            self.set("youtube.queries", [*queries, "gaming news", "new game update"])
        self.set("creator.format", self.text("What format do you make?", c.format))
        self.set("creator.tone", self.text("What tone?", c.tone))
        while True:
            hours = self.text(
                "How many hours do you need to make and post a Short?", str(c.turnaround_hours)
            )
            if hours.isdigit() and 1 <= int(hours) <= 336:
                break
            self.t.say("Type a whole number from 1 to 336.")
        self.set("creator.turnaround_hours", int(hours))
        footage = c.footage_available
        if games != self.config.my_games and not self.config_path.exists():
            footage = [f"My own {' and '.join(games[:3])} recordings"] if games else []
        self.set("creator.footage_available", self.many("What footage do you have?", footage))
        self.set("creator.avoid", self.many("Any topics to avoid?", c.avoid))

    def schedule(self) -> None:
        self.heading("Timing")
        while True:
            zone = self.text("Your timezone, like Europe/London", self.config.timezone)
            try:
                ZoneInfo(zone)
                break
            except (KeyError, ValueError, OSError):
                self.t.say(
                    "I don't know that one. Find yours at "
                    "https://en.wikipedia.org/wiki/List_of_tz_database_time_zones"
                )
        self.set("timezone", zone)
        digest = self.clock(
            "What time should the daily digest arrive?", self.config.discord.digest_time
        )
        self.set("discord.digest_time", digest)
        quiet = self.config.discord.quiet_hours
        if self.yes("Do you want quiet hours, when nothing is posted?", quiet is not None):
            start = self.clock("They start at", quiet.start if quiet else time(23))
            end = self.clock("They end at", quiet.end if quiet else time(8))
            self.set("discord.quiet_hours", {"start": start, "end": end})
        elif quiet:
            self.set("discord.quiet_hours", None)

    def clock(self, question: str, default: time) -> str:
        while True:
            answer = self.text(f"{question} (24-hour, like 18:00)", default.strftime("%H:%M"))
            if re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", answer):
                return answer.zfill(5)
            self.t.say("Use a 24-hour time such as 09:30 or 18:00.")

    def youtube(self) -> None:
        self.heading("YouTube key (free)")
        self.t.say(
            "1. Open https://console.cloud.google.com and create a project.\n"
            '2. Search for "YouTube Data API v3" and press Enable.\n'
            "3. Open APIs & Services > Credentials > Create credentials > API key.\n"
            "4. Restrict the key to the YouTube Data API v3, then copy it."
        )
        saved = self.key("YOUTUBE_API_KEY", lambda k: checks.check_youtube(self.client, k))
        self.set("youtube.enabled", saved)
        if not saved:
            self.t.say("Skipped, so YouTube is off. Run setup again to add it.")

    def ai(self) -> None:
        self.heading("AI service")
        names = list(PRESETS)
        for number, name in enumerate(names, 1):
            self.t.say(f"{number:>2}. {name}: {PRESET_NOTES[name]}")
        while True:
            default = str(names.index(self.config.ai.preset) + 1)
            choice = self.text("Which one? Type its number", default)
            if choice.isdigit() and 1 <= int(choice) <= len(names):
                preset = names[int(choice) - 1]
            elif choice.lower() in names:
                preset = choice.lower()
            else:
                self.t.say(f"Type a number from 1 to {len(names)}.")
                continue
            if self.ai_service(preset) or not self.yes("Try the AI step again?", True):
                return

    def ai_service(self, preset: str) -> bool:
        same = preset == self.config.ai.preset
        settings: dict[str, Any] = self.config.ai.model_dump() if same else {}
        settings["preset"] = preset
        if preset == "custom":
            settings["base_url"] = self.text(
                "The service's address, ending in /v1", settings.get("base_url") or ""
            )
            if not re.fullmatch(r"https?://\S+", settings["base_url"]):
                self.t.say("That isn't a web address starting with http:// or https://.")
                return False
        if preset in ("ollama", "lmstudio"):
            self.t.say(
                "Make sure it's running with a model downloaded, and that it accepts connections "
                'from Docker.\nThe README explains how under "Local models".'
            )
        else:
            page = KEY_PAGES.get(preset)
            self.t.say(f"Create a key at {page}" if page else "Enter its key if it needs one.")
            value = self.keep_existing("AI_API_KEY") if same else None
            value = value or self.t.ask_secret("Paste the key here:")
            if value:
                self.secret("AI_API_KEY", value)
            elif preset != "custom":
                self.t.say("This service needs a key.")
                return False
        if preset in ("ollama", "lmstudio"):
            self.secret("AI_API_KEY", "")

        settings["model"] = settings.get("model") or "none"
        try:
            endpoint = resolve(AISettings.model_validate(settings), self.secrets)
        except (ConfigError, ValueError) as exc:
            self.t.say(f"That didn't work: {exc}")
            return False
        models = checks.list_models(self.client, endpoint)
        current = self.config.ai.model if same else ""
        while True:
            settings["model"] = self.pick_model(models, current)
            if not settings["model"]:
                return False
            settings["fallback_models"] = []
            ready = resolve(AISettings.model_validate(settings), self.secrets)
            works = self.attempt(
                lambda ready=ready: checks.check_ai(
                    self.client, ready, self.storage, self.config, datetime.now(UTC)
                )
            )
            if works or self.yes("Use this model anyway?", False):
                break
            current = ""
        if models and self.yes("Pick a backup model, in case this one is busy?", False):
            backup = self.pick_model(models, "")
            if backup and backup != settings["model"]:
                settings["fallback_models"] = [backup]
        for name in ("preset", "model", "fallback_models"):
            self.set(f"ai.{name}", settings[name])
        if preset == "custom" or self.config.ai.base_url:
            self.set("ai.base_url", settings.get("base_url"))
        if not same:
            for name in ("adapter", "extra_headers", "extra_body"):  # belonged to the old service
                if getattr(self.config.ai, name):
                    self.set(f"ai.{name}", None if name == "adapter" else {})
        return True

    def pick_model(self, models: list[checks.ModelInfo], current: str) -> str:
        """Choose from the service's live list, or type an ID if it has none."""
        if not models:
            self.t.say("I couldn't get a list of models from this service.")
            return self.text("Type the exact model ID (or Enter to go back)", current)
        shown = models
        if any(m.free for m in models) and self.yes("Show only free models?", True):
            shown = [m for m in shown if m.free]
        if any(m.structured for m in shown) and self.yes(
            "Show only models with structured output? They are the most reliable here.", True
        ):
            shown = [m for m in shown if m.structured]
        pool = shown
        while True:
            for number, model in enumerate(shown[:SHOWN], 1):
                extra = f" (retires {model.retires})" if model.retires else ""
                self.t.say(f"{number:>2}. {model.id}{extra}")
            if len(shown) > SHOWN:
                self.t.say(f"...and {len(shown) - SHOWN} more.")
            answer = self.text("Type a number, a full model ID, or a word to search for", current)
            if answer.isdigit() and 1 <= int(answer) <= min(len(shown), SHOWN):
                return shown[int(answer) - 1].id
            if any(answer == m.id for m in models):
                return answer
            if not answer:
                if self.yes("Go back without choosing?", False):
                    return ""
                continue
            matches = [m for m in pool if answer.lower() in m.id.lower()]
            if not matches:
                if self.yes(f'Nothing matches. Use "{answer}" as the exact ID?', False):
                    return answer
                matches = pool
            shown = matches

    def sharing(self) -> None:
        if not self.secrets.youtube_api_key:
            return
        self.heading("YouTube titles and your AI service")
        self.t.say(
            "The AI can also see YouTube video titles and publish times. That gives more ideas.\n"
            "YouTube's rules don't clearly say whether this is allowed, so it's your decision.\n"
            "COMPLIANCE.md has the details. If you say no, ideas come from news and Steam."
        )
        self.set("ai.share_youtube_with_ai", self.yes("Share YouTube titles with the AI?"))

    def discord(self) -> None:
        self.heading("Discord")
        self.t.say(
            "In Discord, open the channel's settings (the gear) > Integrations > Webhooks >\n"
            "New Webhook, then Copy Webhook URL. You need the Manage Webhooks permission.\n"
            "I'll post a test message to it."
        )

        def test(url: str) -> str:
            address = webhook_url(checks.with_secret(self.secrets, discord_webhook_url=url))
            Discord(address, self.client).post(
                content="✅ shorts-scout is connected. Ideas will appear here."
            )
            return "Test message sent. Check your channel."

        if not self.key("DISCORD_WEBHOOK_URL", test):
            self.t.say("Skipped. The app can't start without it, so run setup again when ready.")

    def twitch(self) -> None:
        self.heading("Twitch (optional)")
        self.t.say(
            "Twitch only nudges the ranking and shows in your terminal. Most people can skip it."
        )
        if not self.yes("Set up Twitch?", self.config.twitch.enabled):
            self.set("twitch.enabled", False)
            return
        self.t.say(
            "Turn on two-factor sign-in for your Twitch account, then open\n"
            "https://dev.twitch.tv/console/apps and register an application. Use\n"
            "https://localhost as the redirect URL. Copy the Client ID, then press New Secret."
        )
        client_id = self.t.ask("Client ID:")
        secret = self.t.ask_secret("Client secret:")
        hide(secret)
        secrets = checks.with_secret(
            self.secrets, twitch_client_id=client_id, twitch_client_secret=secret
        )
        ctx = Context(self.config, secrets, self.storage, self.client, datetime.now(UTC))
        works = bool(client_id and secret) and self.attempt(lambda: checks.check_twitch(ctx))
        if works:
            self.secret("TWITCH_CLIENT_ID", client_id)
            self.secret("TWITCH_CLIENT_SECRET", secret)
        else:
            self.t.say("Twitch stays off. You can run setup again later.")
        self.set("twitch.enabled", works)

    def write(self) -> None:
        Config.model_validate(yaml.safe_load(self.yaml))  # never save settings that won't load
        save(self.env_path, self.env, private=True)
        save(self.config_path, self.yaml)
        self.heading("Done")
        self.t.say(
            "Saved config/config.yaml and config/.env.\n"
            "Start it with:       docker compose up -d\n"
            "Check everything:    docker compose run --rm shorts-scout doctor\n"
            "Try one run safely:  docker compose run --rm shorts-scout run-once --dry-run\n"
            "Already running? Use: docker compose restart"
        )
