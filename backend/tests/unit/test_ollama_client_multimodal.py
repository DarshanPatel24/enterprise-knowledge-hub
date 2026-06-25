"""Unit tests for the Ollama client's multimodal completion path."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import httpx
import pytest

from app.core.exceptions import InfrastructureError
from app.services.generation.ollama_client import OllamaClient


def _client() -> OllamaClient:
    return OllamaClient(base_url="http://localhost:11434/", model="qwen2.5vl")


def test_complete_multimodal_sends_images_field() -> None:
    response = MagicMock()
    response.json.return_value = {"response": "  it is an error dialog  "}
    response.raise_for_status.return_value = None

    with patch(
        "app.services.generation.ollama_client.httpx.post", return_value=response
    ) as post:
        answer = _client().complete_multimodal("describe this", ["BASE64DATA"])

    assert answer == "it is an error dialog"
    url = post.call_args.args[0]
    assert url == "http://localhost:11434/api/generate"
    payload = post.call_args.kwargs["json"]
    assert payload["prompt"] == "describe this"
    assert payload["images"] == ["BASE64DATA"]
    assert payload["model"] == "qwen2.5vl"


def test_complete_multimodal_raises_infrastructure_error_on_http_error() -> None:
    with patch(
        "app.services.generation.ollama_client.httpx.post",
        side_effect=httpx.ConnectError("down"),
    ):
        with pytest.raises(InfrastructureError):
            _client().complete_multimodal("prompt", ["img"])
