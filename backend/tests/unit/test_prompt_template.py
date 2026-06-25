"""Unit tests for grounded RAG prompt construction."""

from __future__ import annotations

from app.services.generation.prompt_template import FALLBACK_RESPONSE, PromptTemplate
from app.services.retrieval.context_builder import ContextWindow


def test_fallback_response_is_exact_mandated_string() -> None:
    assert (
        FALLBACK_RESPONSE
        == "I could not find this information in the enterprise knowledge base."
    )


def test_prompt_includes_query_and_context() -> None:
    window = ContextWindow(context_text="[1] Acme revenue was $5M.", citations=())
    prompt = PromptTemplate().build_rag_prompt("What was revenue?", window)

    assert "What was revenue?" in prompt
    assert "[1] Acme revenue was $5M." in prompt
    assert FALLBACK_RESPONSE in prompt


def test_prompt_handles_empty_context() -> None:
    window = ContextWindow(context_text="", citations=())
    prompt = PromptTemplate().build_rag_prompt("q", window)
    assert "(no context available)" in prompt
