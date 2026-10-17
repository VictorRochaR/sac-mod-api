import httpx
import pytest

from app.domain.entities import LlmConfig
from app.domain.errors import LlmUnavailable
from app.infra.llm_client import OpenAICompatibleClient

CONFIG = LlmConfig(tenant_id="00000000-0000-0000-0000-000000000000", base_url="https://llm.test/v1", api_key="k", model="m")
OK = {"choices": [{"message": {"content": "olá"}}]}


def make_client(responses, sleeps=None):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        item = responses[min(len(calls), len(responses)) - 1]
        if isinstance(item, Exception):
            raise item
        return item

    client = OpenAICompatibleClient(
        timeout=5, transport=httpx.MockTransport(handler), sleep=(sleeps.append if sleeps is not None else lambda s: None)
    )
    return client, calls


def complete(client):
    return client.complete(CONFIG, [{"role": "user", "content": "oi"}], 0.0)


def test_sends_openai_compatible_request():
    client, calls = make_client([httpx.Response(200, json=OK)])
    assert complete(client) == "olá"
    request = calls[0]
    assert str(request.url) == "https://llm.test/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer k"


def test_retries_transient_failures_with_backoff_then_succeeds():
    sleeps = []
    client, calls = make_client(
        [httpx.Response(503, json={"error": "busy"}), httpx.ConnectTimeout("slow"), httpx.Response(200, json=OK)],
        sleeps,
    )
    assert complete(client) == "olá"
    assert len(calls) == 3 and sleeps == [1.0, 2.0]


def test_gives_up_after_max_attempts():
    client, calls = make_client([httpx.Response(429)])
    with pytest.raises(LlmUnavailable, match="3 attempts"):
        complete(client)
    assert len(calls) == 3


def test_does_not_retry_client_errors():
    client, calls = make_client([httpx.Response(401, json={"error": "bad key"})])
    with pytest.raises(LlmUnavailable, match="401"):
        complete(client)
    assert len(calls) == 1


@pytest.mark.parametrize("payload", [{}, {"choices": []}, {"choices": [{"message": {"content": None}}]}, {"choices": [{"message": {"content": "  "}}]}])
def test_empty_or_malformed_payload_is_retried_then_fails(payload):
    client, calls = make_client([httpx.Response(200, json=payload)])
    with pytest.raises(LlmUnavailable):
        complete(client)
    assert len(calls) == 3
