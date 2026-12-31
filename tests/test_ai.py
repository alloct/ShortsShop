import httpx
import pytest
from conftest import NOW, FakeAI, chat, json_response
from pydantic import BaseModel

from shorts_scout.ai.base import AIError, Kind, Level
from shorts_scout.ai.client import CapReached, extract_json, json_schema
from shorts_scout.ai.presets import PRESETS, reach_host, resolve
from shorts_scout.config import AISettings, ConfigError, Secrets
from shorts_scout.models import Verdict


class Out(BaseModel):
    n: int


GOOD = {"n": 1}


def fail(status, message="no", headers=None):
    return json_response({"error": {"message": message, "code": status}}, status, headers)


def no_schema():
    return fail(400, "response_format json_schema is not supported by this model")


def no_json_mode():
    return fail(400, "'response_format.type' must be 'json_schema' or 'text'")


def ask(ai):
    return ai.ask("SYSTEM", "USER", Out)


# Output levels


def test_strict_schema_first(make_ai):
    fake = FakeAI(chat(GOOD))
    answer = ask(make_ai(fake))
    assert (answer.value.n, answer.level) == (1, Level.SCHEMA)
    [body] = fake.bodies
    schema = body["response_format"]["json_schema"]
    assert schema["strict"] is True
    assert schema["schema"]["additionalProperties"] is False
    assert "provider" not in body and "temperature" not in body
    assert fake.requests[0].headers["Authorization"] == "Bearer ai-secret-key"


def test_falls_to_json_mode_then_remembers(make_ai):
    assert ask(make_ai(FakeAI(no_schema(), chat(GOOD)))).level is Level.JSON_MODE
    fake = FakeAI(chat(GOOD))
    ask(make_ai(fake))  # a new client, same database
    [body] = fake.bodies
    assert body["response_format"] == {"type": "json_object"}
    assert '"additionalProperties": false' in body["messages"][0]["content"]


def test_falls_to_plain_prompt(make_ai):
    fake = FakeAI(no_schema(), no_json_mode(), chat('Sure!\n```json\n{"n": 1}\n```'))
    assert ask(make_ai(fake)).level is Level.PROMPT
    assert "response_format" not in fake.bodies[2]


def test_level_is_remembered_per_model(make_ai):
    ask(make_ai(FakeAI(no_schema(), chat(GOOD)), "model-a"))
    fake = FakeAI(chat(GOOD))
    ask(make_ai(fake, "model-b"))
    assert fake.bodies[0]["response_format"]["type"] == "json_schema"


@pytest.mark.parametrize(
    "response",
    [
        fail(400, "context length exceeded"),
        fail(400, "Invalid schema for response_format: bad thing"),
        fail(404, "No endpoints found for model-a"),
    ],
)
def test_other_errors_do_not_lower_the_level(make_ai, response):
    fake = FakeAI(response)
    with pytest.raises(AIError):
        ask(make_ai(fake))
    assert len(fake.requests) == 1


def test_openrouter_requires_parameters_and_understands_its_404(make_ai):
    fake = FakeAI(
        fail(404, "No endpoints found that can handle the requested parameters."), chat(GOOD)
    )
    ai = make_ai(
        fake,
        base_url="https://openrouter.ai/api/v1",
        extra_body={"provider": {"data_collection": "deny"}},
    )
    assert ask(ai).level is Level.JSON_MODE
    assert fake.bodies[0]["provider"] == {"require_parameters": True, "data_collection": "deny"}


def test_openai_uses_its_newer_token_setting(make_ai):
    fake = FakeAI(chat(GOOD))
    ask(make_ai(fake, base_url="https://api.openai.com/v1"))
    assert "max_completion_tokens" in fake.bodies[0]
    assert "max_tokens" not in fake.bodies[0]


# Bad answers


@pytest.mark.parametrize("bad", ["not json at all", '{"n": "x"}', '{"n": 1', "[]"])
def test_bad_output_is_retried_once_with_feedback(make_ai, bad):
    fake = FakeAI(chat(bad), chat(GOOD))
    assert ask(make_ai(fake)).value.n == 1
    messages = fake.bodies[1]["messages"]
    assert "previous answer was rejected" in messages[1]["content"]
    assert "JSON schema" in messages[0]["content"]


def test_bad_output_twice_stops_without_trying_fallbacks(make_ai):
    fake = FakeAI(chat("bad"), chat("bad"))
    with pytest.raises(AIError, match="unusable twice") as caught:
        ask(make_ai(fake, "model-a", "model-b"))
    assert caught.value.kind is Kind.INVALID
    assert len(fake.requests) == 2


def test_cut_off_and_refused_answers_are_invalid(make_ai):
    cut = json_response({"choices": [{"message": {"content": "{"}, "finish_reason": "length"}]})
    refused = json_response({"choices": [{"message": {"refusal": "no", "content": None}}]})
    with pytest.raises(AIError, match="declined"):
        ask(make_ai(FakeAI(cut, refused)))


@pytest.mark.parametrize(
    "text",
    [
        '{"n": 1}',
        '<think>maybe {"n": 9}?</think>{"n": 1}',
        'Here {you go}: {"n": 1} hope it helps',
    ],
)
def test_extract_json(text):
    assert extract_json(text) == {"n": 1}


# Errors


@pytest.mark.parametrize(
    ("status", "message"), [(401, "rejected the key"), (402, "out of credits")]
)
def test_account_errors_stop_everything(make_ai, status, message):
    fake = FakeAI(fail(status))
    with pytest.raises(AIError, match=message):
        ask(make_ai(fake, "model-a", "model-b"))
    assert len(fake.requests) == 1


def test_missing_model_is_not_retried_but_uses_the_fallback(make_ai):
    fake = FakeAI(fail(404, "model not found"), chat(GOOD))
    ai = make_ai(fake, "model-a", "model-b")
    assert ask(ai).model == "model-b"
    assert ai.waits == []


def test_missing_model_is_explained(make_ai):
    with pytest.raises(AIError, match='"model-a" wasn\'t found'):
        ask(make_ai(FakeAI(fail(404, "model not found"))))


def test_429_waits_as_asked(make_ai):
    fake = FakeAI(fail(429, headers={"Retry-After": "9"}), chat(GOOD))
    ai = make_ai(fake)
    ask(ai)
    assert ai.waits == [9]


def test_long_waits_go_to_the_fallback(make_ai):
    reset = str(int((NOW.timestamp() + 10**9) * 1000))  # milliseconds, far away
    fake = FakeAI(fail(429, headers={"X-RateLimit-Reset": reset}), chat(GOOD))
    ai = make_ai(fake, "model-a", "model-b")
    assert ask(ai).model == "model-b"
    assert ai.waits == []


def test_server_errors_and_timeouts_retry_then_fall_back(make_ai):
    fake = FakeAI(fail(503), httpx.ReadTimeout("slow"), chat(GOOD))
    assert ask(make_ai(fake, "model-a", "model-b")).model == "model-b"


def test_error_inside_a_200_response(make_ai):
    inside = json_response({"choices": [{"error": {"code": 502, "message": "host down"}}]})
    assert ask(make_ai(FakeAI(inside, chat(GOOD)))).value.n == 1


def test_key_is_not_sent_to_a_redirect(make_ai):
    fake = FakeAI(httpx.Response(302, headers={"Location": "https://evil.example/"}))
    with pytest.raises(AIError):
        ask(make_ai(fake))
    assert len(fake.requests) == 1


# Caps


def test_run_cap_counts_retries_levels_and_fallbacks(make_ai):
    fake = FakeAI(no_schema(), fail(503), fail(503), chat(GOOD))
    with pytest.raises(CapReached, match="limit of 3"):
        ask(make_ai(fake, "model-a", "model-b", run=3))
    assert len(fake.requests) == 3


def test_daily_cap_survives_restarts(make_ai):
    ask(make_ai(FakeAI(chat(GOOD)), day=1))
    fake = FakeAI()
    with pytest.raises(CapReached, match="for today") as caught:
        ask(make_ai(fake, day=1))
    assert caught.value.daily
    assert fake.requests == []


# Anthropic


def claude(text='{"n": 1}', stop="end_turn"):
    blocks = [{"type": "thinking", "thinking": "hmm"}, {"type": "text", "text": text}]
    usage = {"input_tokens": 3, "output_tokens": 4}
    return json_response({"content": blocks, "stop_reason": stop, "usage": usage})


def test_anthropic_request(make_ai):
    fake = FakeAI(claude())
    ai = make_ai(fake, adapter="anthropic", base_url="https://api.anthropic.com")
    assert ask(ai).value.n == 1
    request, [body] = fake.requests[0], fake.bodies
    assert str(request.url) == "https://api.anthropic.com/v1/messages"
    assert request.headers["x-api-key"] == "ai-secret-key"
    assert "Authorization" not in request.headers
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["system"] == "SYSTEM" and "temperature" not in body


def test_anthropic_falls_straight_to_prompt(make_ai):
    fake = FakeAI(fail(400, "output_config: this model does not support it"), claude())
    ai = make_ai(fake, adapter="anthropic", base_url="https://api.anthropic.com")
    assert ask(ai).level is Level.PROMPT


@pytest.mark.parametrize("stop", ["refusal", "max_tokens", "schema_enforcement_failed"])
def test_anthropic_only_trusts_finished_answers(make_ai, stop):
    fake = FakeAI(claude(stop=stop), claude())
    ai = make_ai(fake, adapter="anthropic", base_url="https://api.anthropic.com")
    ask(ai)
    assert len(fake.requests) == 2


# Settings


def test_local_model_needs_no_key(make_ai):
    endpoint = resolve(AISettings(preset="ollama", model="m"), Secrets())
    assert endpoint.api_key is None
    fake = FakeAI(chat(GOOD))
    ask(make_ai(fake, base_url=endpoint.base_url, api_key=None))
    assert "Authorization" not in fake.requests[0].headers


def test_local_addresses_reach_the_host_from_docker(monkeypatch):
    settings = AISettings(preset="lmstudio", model="m")
    monkeypatch.setenv("SHORTS_SCOUT_IN_DOCKER", "1")
    assert resolve(settings, Secrets()).base_url == "http://host.docker.internal:1234/v1"
    assert reach_host("https://ai.example/v1") == "https://ai.example/v1"


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"model": ""}, "No AI model"),
        ({"model": "m"}, "AI_API_KEY"),
        ({"model": "m", "preset": "custom"}, "base_url"),
    ],
)
def test_incomplete_settings_are_explained(settings, message):
    with pytest.raises(ConfigError, match=message):
        resolve(AISettings(**settings), Secrets())


def test_every_preset_can_be_chosen_and_overridden():
    for name in PRESETS:
        settings = AISettings(
            preset=name, model="m", base_url="https://x.example/v1", adapter="anthropic"
        )
        endpoint = resolve(settings, Secrets())
        assert (endpoint.base_url, endpoint.adapter) == ("https://x.example/v1", "anthropic")


def test_schema_fits_strict_mode_rules():
    text = str(json_schema(Verdict))
    for keyword in ("$ref", "$defs", "minimum", "maxItems", "maxLength", "'default'"):
        assert keyword not in text
    idea = json_schema(Verdict)["properties"]["ideas"]["items"]
    assert set(idea["required"]) == set(idea["properties"])
    assert "title" in idea["properties"]
