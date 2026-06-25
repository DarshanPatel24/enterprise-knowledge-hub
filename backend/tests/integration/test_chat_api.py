"""Integration tests for the anonymous chat API endpoint."""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.dependencies import get_chat_generator
from app.main import app
from app.services.generation.answer_generator import AnswerResult


@pytest.fixture
def chat_generator() -> MagicMock:
    generator = MagicMock()
    generator.answer.return_value = AnswerResult(
        answer="Restart the service from the admin panel.",
        citations=(),
        confidence=0.88,
        fallback_used=False,
    )
    return generator


@pytest.fixture
def client(chat_generator: MagicMock) -> Iterator[TestClient]:
    app.dependency_overrides[get_chat_generator] = lambda: chat_generator
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_chat_text_only_happy_path(
    client: TestClient, chat_generator: MagicMock
) -> None:
    response = client.post(
        "/api/v1/chat",
        json={"message": "How do I restart it?", "history": [], "top_k": 5},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "Restart the service from the admin panel."
    assert body["confidence"] == 0.88
    assert body["fallback_used"] is False
    assert chat_generator.answer.call_args.kwargs["image_b64"] is None


def test_chat_is_anonymous(client: TestClient, chat_generator: MagicMock) -> None:
    """No auth header is required, and retrieval runs with user_id=None."""
    response = client.post(
        "/api/v1/chat",
        json={"message": "hi", "history": [], "top_k": 5},
    )
    assert response.status_code == 200
    assert chat_generator.answer.call_args.kwargs["user_id"] is None


def test_chat_with_image_passes_base64(
    client: TestClient, chat_generator: MagicMock
) -> None:
    response = client.post(
        "/api/v1/chat",
        json={
            "message": "What is this error?",
            "history": [{"role": "user", "content": "hi"}],
            "image_b64": "BASE64DATA",
            "top_k": 5,
        },
    )
    assert response.status_code == 200
    assert chat_generator.answer.call_args.kwargs["image_b64"] == "BASE64DATA"


def test_chat_fallback_when_no_candidates(
    client: TestClient, chat_generator: MagicMock
) -> None:
    chat_generator.answer.return_value = AnswerResult(
        answer="I could not find this information in the enterprise knowledge base.",
        citations=(),
        confidence=0.0,
        fallback_used=True,
    )
    response = client.post(
        "/api/v1/chat",
        json={"message": "unknown topic", "history": [], "top_k": 5},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["fallback_used"] is True
    assert (
        body["answer"]
        == "I could not find this information in the enterprise knowledge base."
    )
