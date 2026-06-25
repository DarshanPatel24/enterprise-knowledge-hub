"""Unit tests for the local Ollama client."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import httpx
import pytest

from app.core.exceptions import InfrastructureError, ValidationError
from app.services.generation.ollama_client import OllamaClient


def _client() -> OllamaClient:
    return OllamaClient(base_url="http://localhost:11434/", model="qwen2.5")


def _http_status_error(status_code: int) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "http://localhost:11434/api/generate")
    response = httpx.Response(status_code, request=request)
    return httpx.HTTPStatusError("error", request=request, response=response)


def test_complete_posts_and_returns_response_field() -> None:
    response = MagicMock()
    response.json.return_value = {"response": "  hello world  "}
    response.raise_for_status.return_value = None

    with patch(
        "app.services.generation.ollama_client.httpx.post", return_value=response
    ) as post:
        answer = _client().complete("prompt text")

    assert answer == "hello world"
    url = post.call_args.args[0]
    assert url == "http://localhost:11434/api/generate"
    assert post.call_args.kwargs["json"]["prompt"] == "prompt text"


def test_complete_raises_infrastructure_error_on_http_error() -> None:
    with patch(
        "app.services.generation.ollama_client.httpx.post",
        side_effect=httpx.ConnectError("down"),
    ):
        with pytest.raises(InfrastructureError):
            _client().complete("prompt")


def test_complete_sends_keep_alive() -> None:
    response = MagicMock()
    response.json.return_value = {"response": "ok"}
    response.raise_for_status.return_value = None

    client = OllamaClient(
        base_url="http://localhost:11434/", model="qwen2.5", keep_alive="15m"
    )
    with patch(
        "app.services.generation.ollama_client.httpx.post", return_value=response
    ) as post:
        client.complete("prompt text")

    assert post.call_args.kwargs["json"]["keep_alive"] == "15m"


def test_complete_does_not_retry_on_4xx() -> None:
    response = MagicMock()
    response.raise_for_status.side_effect = _http_status_error(400)

    with patch(
        "app.services.generation.ollama_client.httpx.post", return_value=response
    ) as post:
        with pytest.raises(ValidationError):
            _client().complete("prompt")

    # A 4xx is a permanent client error: it must be attempted exactly once.
    assert post.call_count == 1


def test_complete_retries_on_5xx() -> None:
    response = MagicMock()
    response.raise_for_status.side_effect = _http_status_error(503)

    client = OllamaClient(
        base_url="http://localhost:11434/",
        model="qwen2.5",
        max_retry_attempts=2,
        retry_base_delay=0.0,
    )
    with patch(
        "app.services.generation.ollama_client.httpx.post", return_value=response
    ) as post:
        with pytest.raises(InfrastructureError):
            client.complete("prompt")

    assert post.call_count == 2


def test_health_check_true_on_200() -> None:
    response = MagicMock(status_code=200)
    with patch(
        "app.services.generation.ollama_client.httpx.get", return_value=response
    ):
        assert _client().health_check() is True


def test_health_check_false_on_error() -> None:
    with patch(
        "app.services.generation.ollama_client.httpx.get",
        side_effect=httpx.ConnectError("down"),
    ):
        assert _client().health_check() is False
