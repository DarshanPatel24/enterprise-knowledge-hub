"""Unit tests for ChatGenerator text/vision model routing.

Text-only turns must use the text model (``complete``); turns with an image
must use the vision model (``complete_multimodal``). Routing to the wrong model
is what made plain text chat appear to hang.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

from app.services.generation.chat_generator import ChatGenerator


def _build_generator() -> tuple[ChatGenerator, MagicMock, MagicMock]:
    text_client = MagicMock()
    text_client.complete.return_value = "TEXT_ANSWER"
    vision_client = MagicMock()
    vision_client.complete_multimodal.return_value = "VISION_ANSWER"

    search = MagicMock()
    search.search.return_value = [SimpleNamespace(score=0.5)]
    reranker = MagicMock()
    reranker.rerank.return_value = [SimpleNamespace(score=0.5)]
    context_builder = MagicMock()
    context_builder.build.return_value = SimpleNamespace(citations=())
    prompt = MagicMock()
    prompt.build_chat_prompt.return_value = "PROMPT"
    audit = MagicMock()

    generator = ChatGenerator(
        hybrid_search=search,
        reranker=reranker,
        context_builder=context_builder,
        ollama_client=text_client,
        vision_ollama_client=vision_client,
        prompt_template=prompt,
        audit_service=audit,
    )
    return generator, text_client, vision_client


def test_text_only_turn_uses_text_model() -> None:
    generator, text_client, vision_client = _build_generator()

    result = generator.answer("Hello", user_id=None, history=[])

    text_client.complete.assert_called_once_with("PROMPT")
    vision_client.complete_multimodal.assert_not_called()
    assert result.answer == "TEXT_ANSWER"


def test_image_turn_uses_vision_model() -> None:
    generator, text_client, vision_client = _build_generator()

    result = generator.answer("Describe", user_id=None, history=[], image_b64="B64")

    vision_client.complete_multimodal.assert_called_once_with("PROMPT", ["B64"])
    text_client.complete.assert_not_called()
    assert result.answer == "VISION_ANSWER"
