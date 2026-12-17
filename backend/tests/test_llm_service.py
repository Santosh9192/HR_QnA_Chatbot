"""Unit tests for app.services.llm_service.

A mocked HTTP transport stands in for Ollama. No server is needed.
"""

import json

import httpx
import pytest

from app.config import settings
from app.services.llm_service import (
    InvalidLLMRequestError,
    InvalidLLMResponseError,
    LLMConnectionError,
    LLMHTTPError,
    LLMModelNotFoundError,
    LLMService,
    LLMTimeoutError,
)

MESSAGES = [
    {"role": "system", "content": "Answer only from the passages."},
    {"role": "user", "content": "How many leave days do I get?"},
]


def make_service(handler, **kwargs):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return LLMService(client=client, **kwargs)


def ollama_answer(content="You get 20 days (handbook.pdf, page 3)."):
    return httpx.Response(
        200,
        json={
            "model": "qwen2.5:1.5b",
            "message": {"role": "assistant", "content": content},
            "done": True,
        },
    )


# ---------------------------------------------------------------------------
# Success
# ---------------------------------------------------------------------------


def test_successful_ollama_response():
    captured = {}

    def handler(request):
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content)
        return ollama_answer("  20 days (handbook.pdf, page 3).  ")

    service = make_service(handler)
    answer = service.generate(MESSAGES)

    assert answer == "20 days (handbook.pdf, page 3)."
    assert captured["url"] == settings.ollama_chat_url
    assert captured["body"]["model"] == settings.llm_model
    assert captured["body"]["stream"] is False
    assert captured["body"]["messages"] == MESSAGES
    # Temperature is always sent, even when it is 0.
    assert captured["body"]["options"] == {"temperature": 0.0}


def test_json_mode_sends_the_ollama_format_option():
    captured = {}

    def handler(request):
        captured["body"] = json.loads(request.content)
        return ollama_answer('{"claims": []}')

    answer = make_service(handler).generate(MESSAGES, json_mode=True)

    assert answer == '{"claims": []}'
    assert captured["body"]["format"] == "json"


def test_json_format_is_not_sent_by_default():
    captured = {}

    def handler(request):
        captured["body"] = json.loads(request.content)
        return ollama_answer()

    make_service(handler).generate(MESSAGES)

    assert "format" not in captured["body"]


def test_model_and_url_are_configurable():
    captured = {}

    def handler(request):
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content)
        return ollama_answer()

    service = make_service(
        handler,
        model="llama3.2:3b",
        chat_url="http://127.0.0.1:9999/api/chat",
        temperature=0.2,
    )
    service.generate(MESSAGES)

    assert service.model == "llama3.2:3b"
    assert captured["url"] == "http://127.0.0.1:9999/api/chat"
    assert captured["body"]["model"] == "llama3.2:3b"
    assert captured["body"]["options"] == {"temperature": 0.2}


def test_defaults_come_from_settings():
    service = make_service(lambda request: ollama_answer())

    assert service.model == settings.llm_model
    assert service.chat_url == settings.ollama_chat_url
    assert service.connect_timeout == settings.llm_connect_timeout
    assert service.request_timeout == settings.llm_request_timeout


# ---------------------------------------------------------------------------
# Server and model errors
# ---------------------------------------------------------------------------


def test_ollama_server_unavailable():
    def handler(request):
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(LLMConnectionError):
        make_service(handler).generate(MESSAGES)


def test_model_not_found():
    def handler(request):
        return httpx.Response(
            404, json={"error": "model 'qwen2.5:1.5b' not found"}
        )

    with pytest.raises(LLMModelNotFoundError):
        make_service(handler).generate(MESSAGES)


def test_model_not_found_with_status_400():
    def handler(request):
        return httpx.Response(
            400, json={"error": "model 'missing' not found, try pulling it"}
        )

    with pytest.raises(LLMModelNotFoundError):
        make_service(handler).generate(MESSAGES)


def test_other_http_error():
    def handler(request):
        return httpx.Response(500, text="internal error")

    with pytest.raises(LLMHTTPError):
        make_service(handler).generate(MESSAGES)


def test_llm_timeout():
    def handler(request):
        raise httpx.ReadTimeout("too slow", request=request)

    with pytest.raises(LLMTimeoutError):
        make_service(handler).generate(MESSAGES)


def test_connect_timeout_is_a_timeout_error():
    def handler(request):
        raise httpx.ConnectTimeout("no connect", request=request)

    with pytest.raises(LLMTimeoutError):
        make_service(handler).generate(MESSAGES)


# ---------------------------------------------------------------------------
# Bad responses
# ---------------------------------------------------------------------------


def test_empty_llm_response():
    def handler(request):
        return ollama_answer("   ")

    with pytest.raises(InvalidLLMResponseError):
        make_service(handler).generate(MESSAGES)


def test_invalid_json_response():
    def handler(request):
        return httpx.Response(200, text="this is not json")

    with pytest.raises(InvalidLLMResponseError):
        make_service(handler).generate(MESSAGES)


@pytest.mark.parametrize(
    "payload",
    [
        [],
        "text",
        {},
        {"message": "not a mapping"},
        {"message": {"role": "assistant"}},
        {"message": {"role": "assistant", "content": None}},
        {"message": {"role": "assistant", "content": "   "}},
        {"error": "model crashed"},
    ],
    ids=[
        "list",
        "text",
        "empty-object",
        "message-text",
        "no-content",
        "content-none",
        "content-empty",
        "error-field",
    ],
)
def test_malformed_response_is_rejected(payload):
    def handler(request):
        return httpx.Response(200, json=payload)

    with pytest.raises(InvalidLLMResponseError):
        make_service(handler).generate(MESSAGES)


# ---------------------------------------------------------------------------
# Request validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "messages",
    [
        [],
        "not a list",
        [{"role": "system"}],
        [{"role": "tool", "content": "x"}],
        [{"role": "user", "content": ""}],
        [{"role": "user", "content": 5}],
        ["not a mapping"],
    ],
    ids=[
        "empty",
        "text",
        "no-content",
        "bad-role",
        "empty-content",
        "content-int",
        "item-text",
    ],
)
def test_invalid_messages_are_rejected(messages):
    with pytest.raises(InvalidLLMRequestError):
        make_service(lambda request: ollama_answer()).generate(messages)


def test_bad_settings_are_rejected():
    with pytest.raises(InvalidLLMRequestError):
        LLMService(model="")
    with pytest.raises(InvalidLLMRequestError):
        LLMService(chat_url="localhost:11434/api/chat")
    with pytest.raises(InvalidLLMRequestError):
        LLMService(connect_timeout=0)
    with pytest.raises(InvalidLLMRequestError):
        LLMService(request_timeout=-1)
    with pytest.raises(InvalidLLMRequestError):
        LLMService(request_timeout=float("nan"))
    with pytest.raises(InvalidLLMRequestError):
        LLMService(temperature=3)


# ---------------------------------------------------------------------------
# Client ownership
# ---------------------------------------------------------------------------


def test_injected_client_is_not_closed():
    client = httpx.Client(
        transport=httpx.MockTransport(lambda request: ollama_answer())
    )
    service = LLMService(client=client)
    service.close()

    assert client.is_closed is False
    client.close()
