"""Runs the real client library against a pretend server, so nothing leaves the machine."""

import json
from collections.abc import Callable

import anthropic
import httpx2
import pytest
from pydantic import SecretStr

from app.config import Settings
from app.services.ai import AnthropicProvider, NoAnswer, build_provider
from app.services.drafts import INSTRUCTIONS, DraftReply

Handler = Callable[[httpx2.Request], httpx2.Response]


def provider(handler: Handler) -> AnthropicProvider:
    client = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler))
    return AnthropicProvider(model="claude-opus-5-6", api_key="secret-key", http_client=client)


def message(text: str | None, stop_reason: str = "end_turn") -> httpx2.Response:
    return httpx2.Response(
        200,
        json={
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": "claude-opus-5-6",
            "content": [] if text is None else [{"type": "text", "text": text}],
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1},
        },
    )


def test_the_request_has_a_schema_and_no_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    sent: list[httpx2.Request] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        return message('{"draft": "Not used for 200 days."}')

    reply = provider(answer).ask(INSTRUCTIONS, "the data", DraftReply)
    assert reply.draft == "Not used for 200 days."
    [request] = sent
    assert request.url.host == "api.anthropic.com"
    assert request.headers["authorization"] == "Bearer secret-key"
    assert set(request.extensions["timeout"].values()) == {15.0}
    body = json.loads(request.content)
    assert body["messages"] == [{"role": "user", "content": "the data"}]
    assert body["system"] == INSTRUCTIONS
    assert body["output_config"]["format"]["schema"]["required"] == ["draft"]
    assert not body.get("tools")


def time_out(request: httpx2.Request) -> httpx2.Response:
    raise httpx2.ReadTimeout("too slow", request=request)


def fail_to_connect(request: httpx2.Request) -> httpx2.Response:
    raise httpx2.ConnectError("no network", request=request)


@pytest.mark.parametrize(
    ("handler", "cause"),
    [
        (time_out, "APITimeoutError"),
        (fail_to_connect, "APIConnectionError"),
        (lambda _: httpx2.Response(401, json={"error": {"message": "secret"}}), "status 401"),
        (lambda _: httpx2.Response(429, json={}), "status 429"),
        (lambda _: httpx2.Response(500, text="oops"), "status 500"),
        (lambda _: message("Sure! Here is a draft."), "wrong format"),
        (lambda _: message('{"draft": "Cut o'), "wrong format"),
        (lambda _: message('{"text": "Wrong key."}'), "wrong format"),
        (lambda _: message('{"draft": "Extra.", "decision": "keep"}'), "wrong format"),
        (lambda _: message('{"draft": "Half."}', "max_tokens"), "stopped: max_tokens"),
        (lambda _: message(None, "refusal"), "stopped: refusal"),
        (
            lambda _: message(None, "schema_enforcement_failed"),
            "stopped: schema_enforcement_failed",
        ),
    ],
)
def test_every_failure_is_no_answer_after_one_try(handler: Handler, cause: str) -> None:
    calls: list[httpx2.Request] = []

    def count(request: httpx2.Request) -> httpx2.Response:
        calls.append(request)
        return handler(request)

    with pytest.raises(NoAnswer) as error:
        provider(count).ask(INSTRUCTIONS, "the data", DraftReply)
    assert str(error.value) == cause
    assert len(calls) == 1


@pytest.mark.parametrize("missing", [None, "ai_provider", "ai_model", "ai_api_key"])
def test_ai_is_on_only_when_all_three_settings_are_there(
    settings_values: dict[str, object], missing: str | None
) -> None:
    values = settings_values | ({missing: None} if missing else {})
    built = build_provider(Settings.model_validate(values))
    assert (built is None) == (missing is not None)


@pytest.fixture
def settings_values() -> dict[str, object]:
    return {
        "database_url": SecretStr("postgresql+psycopg://app:x@localhost/db"),
        "secret_key": SecretStr("s" * 32),
        "ai_provider": "anthropic",
        "ai_model": "claude-opus-5-6",
        "ai_api_key": SecretStr("secret-key"),
    }
