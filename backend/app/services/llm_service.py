"""Call a local Ollama chat model over its HTTP API.

The default endpoint is ``http://localhost:11434/api/chat`` and the default
model is ``qwen2.5:1.5b``. Both come from settings and can be changed in
``.env``. The service never downloads a model. The model must already exist
in the local Ollama installation.

Responses are not streamed: Ollama returns one complete message.
"""

from __future__ import annotations

import json
import logging
import math
from collections.abc import Mapping, Sequence
from urllib.parse import urlparse

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

# Roles that Ollama accepts in a chat request.
ALLOWED_ROLES = ("system", "user", "assistant")


class LLMError(Exception):
    """Base error for the LLM service."""


class InvalidLLMRequestError(LLMError, ValueError):
    """The messages, model, URL or settings are invalid."""


class LLMConnectionError(LLMError, RuntimeError):
    """Ollama is not running or cannot be reached."""


class LLMTimeoutError(LLMError, RuntimeError):
    """Ollama did not answer in time."""


class LLMModelNotFoundError(LLMError, RuntimeError):
    """The configured model is not installed in Ollama."""


class LLMHTTPError(LLMError, RuntimeError):
    """Ollama returned an HTTP error."""


class InvalidLLMResponseError(LLMError, RuntimeError):
    """The response is not valid JSON, has the wrong shape, or is empty."""


def _validate_model(model: object) -> str:
    if not isinstance(model, str) or not model.strip():
        raise InvalidLLMRequestError("The model name must not be empty.")
    return model.strip()


def _validate_chat_url(chat_url: object) -> str:
    if not isinstance(chat_url, str) or not chat_url.strip():
        raise InvalidLLMRequestError("The Ollama chat URL must not be empty.")

    url = chat_url.strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise InvalidLLMRequestError(
            "The Ollama chat URL must be a full http(s) URL."
        )
    return url


def _validate_seconds(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InvalidLLMRequestError(f"{label} must be a positive number.")
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise InvalidLLMRequestError(f"{label} must be a positive number.")
    return seconds


def _validate_keep_alive(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidLLMRequestError("keep_alive must not be empty.")
    return value.strip()


def _validate_temperature(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InvalidLLMRequestError(
            "temperature must be a number between 0 and 2."
        )
    temperature = float(value)
    if not math.isfinite(temperature) or not 0.0 <= temperature <= 2.0:
        raise InvalidLLMRequestError(
            "temperature must be a number between 0 and 2."
        )
    return temperature


def validate_messages(messages: object) -> list[dict[str, str]]:
    """Return a clean copy of the chat messages.

    Raises:
        InvalidLLMRequestError: The list is empty, or an item has a bad role
            or empty content.
    """
    if isinstance(messages, (str, bytes)) or not isinstance(
        messages, Sequence
    ):
        raise InvalidLLMRequestError("messages must be a list of messages.")
    if not messages:
        raise InvalidLLMRequestError("messages must not be empty.")

    clean: list[dict[str, str]] = []
    for index, message in enumerate(messages):
        if not isinstance(message, Mapping):
            raise InvalidLLMRequestError(
                f"Message at index {index} is not a mapping."
            )

        role = message.get("role")
        content = message.get("content")
        if role not in ALLOWED_ROLES:
            raise InvalidLLMRequestError(
                f"Message at index {index} has an invalid role ({role!r})."
            )
        if not isinstance(content, str) or not content.strip():
            raise InvalidLLMRequestError(
                f"Message at index {index} has empty content."
            )

        clean.append({"role": role, "content": content})

    return clean


class LLMService:
    """Send chat messages to a local Ollama model and return its answer."""

    def __init__(
        self,
        model: str | None = None,
        chat_url: str | None = None,
        connect_timeout: float | None = None,
        request_timeout: float | None = None,
        temperature: float | None = None,
        keep_alive: str | None = None,
        client: httpx.Client | None = None,
    ):
        """Create the service.

        Args:
            model: Ollama model name. Default from settings (``LLM_MODEL``).
            chat_url: Full chat endpoint. Default from settings
                (``OLLAMA_CHAT_URL``).
            connect_timeout: Seconds to wait for a connection.
            request_timeout: Seconds to wait for the full response.
            temperature: Sampling temperature, 0..2. Default 0 for stable
                answers.
            keep_alive: How long Ollama keeps the model loaded after a call.
                Default from settings.
            client: Optional HTTP client, for tests. The service closes only
                clients that it created.
        """
        self.model = _validate_model(
            settings.llm_model if model is None else model
        )
        self.chat_url = _validate_chat_url(
            settings.ollama_chat_url if chat_url is None else chat_url
        )
        self.connect_timeout = _validate_seconds(
            settings.llm_connect_timeout
            if connect_timeout is None
            else connect_timeout,
            "connect_timeout",
        )
        self.request_timeout = _validate_seconds(
            settings.llm_request_timeout
            if request_timeout is None
            else request_timeout,
            "request_timeout",
        )
        self.temperature = _validate_temperature(
            settings.llm_temperature
            if temperature is None
            else temperature
        )
        self.keep_alive = _validate_keep_alive(
            settings.llm_keep_alive
            if keep_alive is None
            else keep_alive
        )

        self._owns_client = client is None
        self._client = client or httpx.Client(
            timeout=httpx.Timeout(
                self.request_timeout, connect=self.connect_timeout
            )
        )

    def close(self) -> None:
        """Close the HTTP client if this service created it."""
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> "LLMService":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _build_payload(
        self, messages: list[dict[str, str]], json_mode: bool = False
    ) -> dict[str, object]:
        # Ollama calls these model options. Send temperature 0 too, so the
        # model does not fall back to its random default.
        payload: dict[str, object] = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {"temperature": self.temperature},
        }
        if json_mode:
            # Ollama then returns a single JSON object, not prose.
            payload["format"] = "json"
        return payload

    def _read_content(self, response: httpx.Response) -> str:
        """Return the answer text, or raise InvalidLLMResponseError."""
        try:
            data = response.json()
        except (json.JSONDecodeError, ValueError) as exc:
            raise InvalidLLMResponseError(
                "Ollama returned a response that is not valid JSON."
            ) from exc

        if not isinstance(data, Mapping):
            raise InvalidLLMResponseError(
                "Ollama returned JSON that is not an object."
            )

        # A model error can come with status 200 in some Ollama versions.
        error = data.get("error")
        if error:
            raise InvalidLLMResponseError(
                f"Ollama reported an error: {str(error)[:200]}"
            )

        message = data.get("message")
        if not isinstance(message, Mapping):
            raise InvalidLLMResponseError(
                "Ollama response has no message object."
            )

        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise InvalidLLMResponseError(
                "Ollama returned an empty answer."
            )

        return content.strip()

    def generate(
        self,
        messages: Sequence[Mapping[str, object]],
        json_mode: bool = False,
    ) -> str:
        """Send chat messages and return the model's answer text.

        Args:
            messages: Chat messages with ``role`` (system, user, assistant)
                and non-empty ``content``.
            json_mode: Ask Ollama to return only a JSON object.

        Returns:
            The answer text, without leading or trailing whitespace.

        Raises:
            InvalidLLMRequestError: The messages are malformed.
            LLMConnectionError: Ollama is not reachable.
            LLMTimeoutError: Ollama did not answer in time.
            LLMModelNotFoundError: The model is not installed.
            LLMHTTPError: Ollama returned another HTTP error.
            InvalidLLMResponseError: The body is not valid JSON, is not an
                Ollama chat response, or the answer is empty.
        """
        checked_messages = validate_messages(messages)

        try:
            response = self._client.post(
                self.chat_url,
                json=self._build_payload(
                    checked_messages, json_mode=bool(json_mode)
                ),
            )
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(
                f"Ollama did not answer within {self.request_timeout:g} "
                f"seconds at {self.chat_url}."
            ) from exc
        except httpx.RequestError as exc:
            raise LLMConnectionError(
                f"Could not reach Ollama at {self.chat_url}. "
                f"Is the Ollama server running?"
            ) from exc

        if response.status_code == 404 or (
            response.status_code < 500
            and "not found" in response.text.lower()
        ):
            raise LLMModelNotFoundError(
                f"Ollama model '{self.model}' is not installed. "
                f"Run: ollama pull {self.model}"
            )

        if response.status_code >= 400:
            raise LLMHTTPError(
                f"Ollama returned HTTP {response.status_code}: "
                f"{response.text[:200]}"
            )

        content = self._read_content(response)
        logger.debug(
            "Ollama model '%s' answered with %s character(s).",
            self.model,
            len(content),
        )
        return content


# Default service for the app. Tests inject their own client or fakes.
llm_service = LLMService()


def generate(
    messages: Sequence[Mapping[str, object]], json_mode: bool = False
) -> str:
    """Generate one answer with the default Ollama service."""
    return llm_service.generate(messages, json_mode=json_mode)
