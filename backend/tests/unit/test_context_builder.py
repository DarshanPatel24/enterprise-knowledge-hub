"""Unit tests for context window assembly and citation packaging."""

from __future__ import annotations

from app.domain import Classification, SourceType
from app.domain.search import SearchCandidate
from app.services.retrieval.context_builder import ContextBuilder


def _candidate(chunk_id: str, content: str, *, score: float = 0.5) -> SearchCandidate:
    return SearchCandidate(
        chunk_id=chunk_id,
        document_id=1,
        content=content,
        score=score,
        section_name="Section A",
        page_number=3,
        heading_path="Doc > Section A",
        hierarchy_level=1,
        parent_chunk_id=None,
        classification=Classification.INTERNAL,
        title="Doc",
        source_locator="C:/docs/1.pdf",
        source_type=SourceType.FILE,
    )


def test_builds_numbered_blocks_with_heading_path() -> None:
    builder = ContextBuilder(max_context_tokens=1000)
    window = builder.build([_candidate("c1", "alpha beta"), _candidate("c2", "gamma")])

    assert "[1] Doc > Section A\nalpha beta" in window.context_text
    assert "[2] Doc > Section A\ngamma" in window.context_text
    assert len(window.citations) == 2
    assert window.citations[0].chunk_id == "c1"
    assert window.citations[0].source_locator == "C:/docs/1.pdf"
    assert window.citations[0].page_number == 3


def test_token_budget_stops_adding_candidates() -> None:
    builder = ContextBuilder(max_context_tokens=3)
    big = _candidate("c1", "one two three")  # 3 words, fits as first block
    overflow = _candidate("c2", "four five six")  # would exceed budget

    window = builder.build([big, overflow])

    assert len(window.citations) == 1
    assert window.citations[0].chunk_id == "c1"


def test_first_candidate_always_included_even_if_over_budget() -> None:
    builder = ContextBuilder(max_context_tokens=1)
    window = builder.build([_candidate("c1", "many words here exceed budget")])

    assert len(window.citations) == 1


def test_empty_candidates_returns_empty_window() -> None:
    builder = ContextBuilder(max_context_tokens=1000)
    window = builder.build([])

    assert window.context_text == ""
    assert window.citations == ()
