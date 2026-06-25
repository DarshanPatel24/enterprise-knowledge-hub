"""Integration tests for the answer generation pipeline.

All retrieval and generation collaborators are mocked so these tests assert the
orchestration contract: auditing on every query, the mandated fallback when no
evidence is found, grounded generation on the happy path, and propagation of
infrastructure failures.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from app.core.exceptions import InfrastructureError
from app.domain import Classification, SourceType
from app.domain.search import SearchCandidate
from app.services.generation.answer_generator import AnswerGenerator
from app.services.generation.prompt_template import FALLBACK_RESPONSE
from app.services.retrieval.context_builder import Citation, ContextWindow


def _candidate(score: float = 0.7) -> SearchCandidate:
    return SearchCandidate(
        chunk_id="c1",
        document_id=1,
        content="grounded content",
        score=score,
        section_name="Sec",
        page_number=2,
        heading_path="Doc > Sec",
        hierarchy_level=1,
        parent_chunk_id=None,
        classification=Classification.INTERNAL,
        title="Doc",
        source_locator="C:/docs/1.pdf",
        source_type=SourceType.FILE,
    )


def _citation() -> Citation:
    return Citation(
        chunk_id="c1",
        title="Doc",
        source_locator="C:/docs/1.pdf",
        page_number=2,
        section_name="Sec",
        heading_path="Doc > Sec",
        score=0.7,
    )


@pytest.fixture
def mocks() -> dict[str, MagicMock]:
    return {
        "search": MagicMock(),
        "reranker": MagicMock(),
        "context": MagicMock(),
        "ollama": MagicMock(),
        "prompt": MagicMock(),
        "audit": MagicMock(),
    }


def _build(mocks: dict[str, MagicMock]) -> AnswerGenerator:
    return AnswerGenerator(
        hybrid_search=mocks["search"],
        reranker=mocks["reranker"],
        context_builder=mocks["context"],
        ollama_client=mocks["ollama"],
        prompt_template=mocks["prompt"],
        audit_service=mocks["audit"],
    )


def test_happy_path_returns_grounded_answer(mocks: dict[str, MagicMock]) -> None:
    mocks["search"].search.return_value = [_candidate(0.7)]
    mocks["reranker"].rerank.return_value = [_candidate(0.7)]
    mocks["context"].build.return_value = ContextWindow(
        context_text="[1] Doc > Sec\ngrounded content",
        citations=(_citation(),),
    )
    mocks["prompt"].build_rag_prompt.return_value = "PROMPT"
    mocks["ollama"].complete.return_value = "The answer is grounded [1]."

    generator = _build(mocks)
    result = generator.answer("question", user_id=9, top_k=5)

    assert result.fallback_used is False
    assert result.answer == "The answer is grounded [1]."
    assert len(result.citations) == 1
    assert result.confidence == pytest.approx(0.7)
    mocks["ollama"].complete.assert_called_once_with("PROMPT")


def test_no_candidates_returns_fallback_without_calling_model(
    mocks: dict[str, MagicMock]
) -> None:
    mocks["search"].search.return_value = []

    generator = _build(mocks)
    result = generator.answer("question", user_id=9)

    assert result.fallback_used is True
    assert result.answer == FALLBACK_RESPONSE
    assert result.citations == ()
    assert result.confidence == 0.0
    mocks["ollama"].complete.assert_not_called()


def test_search_is_audited_on_every_query(mocks: dict[str, MagicMock]) -> None:
    mocks["search"].search.return_value = []

    generator = _build(mocks)
    generator.answer("sensitive question", user_id=9)

    mocks["audit"].log_search.assert_called_once()
    kwargs = mocks["audit"].log_search.call_args.kwargs
    assert kwargs["user_id"] == 9
    assert "sensitive question" in kwargs["query_summary"]


def test_model_returning_fallback_marks_fallback_used(
    mocks: dict[str, MagicMock]
) -> None:
    mocks["search"].search.return_value = [_candidate(0.9)]
    mocks["reranker"].rerank.return_value = [_candidate(0.9)]
    mocks["context"].build.return_value = ContextWindow(
        context_text="ctx", citations=(_citation(),)
    )
    mocks["prompt"].build_rag_prompt.return_value = "PROMPT"
    mocks["ollama"].complete.return_value = FALLBACK_RESPONSE

    generator = _build(mocks)
    result = generator.answer("question", user_id=9)

    assert result.fallback_used is True
    assert result.confidence == 0.0


def test_ollama_failure_propagates(mocks: dict[str, MagicMock]) -> None:
    mocks["search"].search.return_value = [_candidate(0.7)]
    mocks["reranker"].rerank.return_value = [_candidate(0.7)]
    mocks["context"].build.return_value = ContextWindow(
        context_text="ctx", citations=(_citation(),)
    )
    mocks["prompt"].build_rag_prompt.return_value = "PROMPT"
    mocks["ollama"].complete.side_effect = InfrastructureError("ollama down")

    generator = _build(mocks)
    with pytest.raises(InfrastructureError):
        generator.answer("question", user_id=9)

    mocks["audit"].log_search.assert_called_once()
