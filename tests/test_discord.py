import json

import httpx
import pytest
from conftest import NOW, json_response, news, ready, video

from shorts_scout.config import ConfigError, Secrets
from shorts_scout.discord import Discord, DiscordError, build_embed, size, webhook_url
from shorts_scout.http import make_client

URL = "https://discord.com/api/webhooks/123/secret-token_1"


def make(*responses, url=URL):
    queue, sent, waits = list(responses), [], []

    def handler(request):
        sent.append(request)
        response = queue.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    discord = Discord(url, make_client(httpx.MockTransport(handler)), sleep=waits.append)
    return discord, sent, waits


def ok(**headers):
    return json_response({}, headers=headers)


def field(embed, name):
    return next(f["value"] for f in embed["fields"] if f["name"] == name)


def test_huge_ideas_fit_the_limits():
    big = "😀*[x](y)_" * 900
    items = [news(f"{n} {big}", publisher="P" * 300, key=str(n)) for n in range(20)]
    beats = [{"start_second": n, "end_second": n + 1, "action": big} for n in range(25)]
    embed = build_embed(
        ready(
            [*items, video(title=big)],
            title=big,
            hook_line=big,
            hook_visual=big,
            why_now=big,
            confidence_reason=big,
            footage_needed=[big] * 30,
            to_check=[big] * 30,
            beats=beats,
            is_rumour=True,
        )
    )
    assert size(embed["title"]) <= 256
    assert len(embed["fields"]) <= 25
    assert all(0 < size(f["value"]) <= 1024 and size(f["name"]) <= 256 for f in embed["fields"])
    total = size(embed["title"]) + size(embed["footer"]["text"])
    assert total + sum(size(f["name"]) + size(f["value"]) for f in embed["fields"]) <= 6000


def test_sources_are_whole_links_from_our_data():
    items = [news(f"Story {n} " + "x" * 90, key=str(n)) for n in range(30)]
    lines = field(build_embed(ready(items)), "Sources").splitlines()
    assert lines and all(line.endswith("(https://example.com/story)") for line in lines)


def test_youtube_figures_are_shown_exactly_and_labelled():
    embed = build_embed(ready([video(views="1234567")]))
    assert "YouTube: [Minecraft trick]" in field(embed, "Sources")
    assert "1234567 views" in field(embed, "Sources")
    assert "As reported by YouTube" in field(embed, "YouTube figures")


def test_rumours_are_labelled():
    assert build_embed(ready(is_rumour=True))["title"].startswith("[RUMOUR]")


def test_outside_text_cannot_format_link_or_mention():
    title = "[click](https://evil.example) <@123> @everyone **x**"
    sources = field(build_embed(ready([news(title)])), "Sources")
    assert "](https://evil" not in sources and "://evil" not in sources
    assert "<@" not in sources and "**" not in sources


def test_mentions_are_always_disabled():
    discord, sent, _ = make(ok())
    discord.post(content="@everyone hi")
    assert json.loads(sent[0].content)["allowed_mentions"] == {"parse": []}
    assert sent[0].url.params["wait"] == "true"


def test_thread_id_in_the_url_is_kept():
    discord, sent, _ = make(ok(), url=URL + "?thread_id=55")
    discord.post(content="hi")
    assert sent[0].url.params["thread_id"] == "55"


def test_waits_when_rate_limited():
    discord, sent, waits = make(json_response({}, 429, {"Retry-After": "3"}), ok())
    discord.post(content="hi")
    assert len(sent) == 2 and 3 in waits


def test_slows_down_before_hitting_the_limit():
    headers = {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset-After": "1.5"}
    discord, _, waits = make(ok(**headers), ok())
    discord.post(content="a")
    assert waits == []
    discord.post(content="b")
    assert waits == [1.5]


@pytest.mark.parametrize("status", [401, 404])
def test_deleted_webhook_is_explained_without_retrying(status):
    discord, sent, _ = make(json_response({}, status))
    with pytest.raises(DiscordError, match="Create a new one") as caught:
        discord.post(content="hi")
    assert len(sent) == 1 and "secret-token" not in str(caught.value)


def test_gives_up_after_three_network_failures():
    discord, sent, _ = make(*[httpx.ConnectError(URL)] * 3)
    with pytest.raises(DiscordError) as caught:
        discord.post(content="hi")
    assert len(sent) == 3 and "secret-token" not in str(caught.value)


@pytest.mark.parametrize(
    "bad", ["", "http://discord.com/api/webhooks/1/a", "https://evil.example/api/webhooks/1/a"]
)
def test_only_discord_webhooks_are_accepted(bad):
    assert webhook_url(Secrets(discord_webhook_url=URL)) == URL
    with pytest.raises(ConfigError):
        webhook_url(Secrets(discord_webhook_url=bad or None))


def test_embed_time_is_the_run_time():
    assert build_embed(ready())["timestamp"] == NOW.isoformat()


def test_link_text_has_no_visible_backslashes_and_cannot_break_the_link():
    title = r"Heist Guide \ (Pro Stealth) | GTA #shorts ](https://evil.example) **x** `y"
    embed = build_embed(ready([news(title)], to_check=["Is it real?"]))
    fields = {f["name"]: f["value"] for f in embed["fields"]}
    assert "\\" not in fields["Sources"] and "://evil" not in fields["Sources"]
    assert fields["Sources"].count("](") == 1
    assert "(Pro Stealth) │ GTA #shorts" in fields["Sources"]
    assert fields["Check first"] == "• Is it real?"
