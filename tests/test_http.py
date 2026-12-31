import httpx
import pytest

from shorts_scout import http
from shorts_scout.http import FetchError, fetch, make_client


def run(responses, **kwargs):
    waits = []
    queue = iter(responses)
    client = make_client(httpx.MockTransport(lambda _: next(queue)))
    try:
        return fetch(client, "https://x.test/", label="X", sleep=waits.append, **kwargs), waits
    except FetchError as exc:
        return exc, waits


def test_retries_and_respects_retry_after():
    body, waits = run(
        [
            httpx.Response(429, headers={"Retry-After": "7"}),
            httpx.Response(500),
            httpx.Response(200, content=b"ok"),
        ]
    )
    assert body == b"ok"
    assert waits == [7, 4]


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_does_not_retry_permanent_errors(status):
    error, waits = run([httpx.Response(status)])
    assert error.status == status
    assert waits == []


def test_gives_up_when_asked_to_wait_too_long():
    error, waits = run([httpx.Response(429, headers={"Retry-After": "3600"})])
    assert error.status == 429
    assert waits == []


def test_refuses_huge_responses(monkeypatch):
    monkeypatch.setattr(http, "MAX_BYTES", 10)
    error, waits = run([httpx.Response(200, content=b"x" * 11)])
    assert "too large" in str(error)
    assert waits == []
