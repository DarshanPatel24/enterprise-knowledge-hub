"""Unit tests for the multi-turn, multimodal chat prompt construction."""

from __future__ import annotations

from app.services.generation.prompt_template import FALLBACK_RESPONSE, PromptTemplate
from app.services.retrieval.context_builder import ContextWindow


def test_chat_prompt_includes_history_turns() -> None:
    window = ContextWindow(context_text="[1] Restart the service.", citations=())
    history = [
        ("user", "How do I fix the crash?"),
        ("assistant", "Check the logs first."),
    ]
    prompt = PromptTemplate().build_chat_prompt(
        "What about the database?", history, window
    )

    assert "How do I fix the crash?" in prompt
    assert "Check the logs first." in prompt
    assert "What about the database?" in prompt
    assert "[1] Restart the service." in prompt
    assert FALLBACK_RESPONSE in prompt


def test_chat_prompt_adds_screenshot_note_when_image_present() -> None:
    window = ContextWindow(context_text="[1] context", citations=())

    with_image = PromptTemplate().build_chat_prompt(
        "What is this error?", [], window, has_image=True
    )
    without_image = PromptTemplate().build_chat_prompt(
        "What is this error?", [], window, has_image=False
    )

    assert "also attached a screenshot" in with_image.lower()
    assert "also attached a screenshot" not in without_image.lower()


def test_chat_prompt_handles_empty_history() -> None:
    window = ContextWindow(context_text="", citations=())
    prompt = PromptTemplate().build_chat_prompt("hello", [], window)

    assert "hello" in prompt
    assert "(no context available)" in prompt
    assert "Conversation so far" not in prompt
