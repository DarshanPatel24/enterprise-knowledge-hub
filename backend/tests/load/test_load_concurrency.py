"""Load / concurrency tests using in-memory stubs.

These exercise the answer pipeline and the metrics collector under concurrent
load with all external systems stubbed. They validate thread-safety and that
no updates are lost under contention. Thresholds are generous; the goal is
correctness under concurrency, not wall-clock benchmarking.

Run with: pytest -m load
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock

import pytest

from app.core.metrics import SEARCH_TOTAL, MetricsCollector
from app.domain import Classification, SourceType
from app.domain.search import SearchCandidate
from app.services.generation.answer_generator import AnswerGenerator
from app.services.retrieval.context_builder import Citation, ContextWindow

pytestmark = pytest.mark.load


def _candidate(score: float = 0.8) -> SearchCandidate:
    return SearchCandidate(
        chunk_id="c1",
        document_id=1,
        content="content",
        score=score,
        section_name="A",
        page_number=1,
        heading_path="Doc > A",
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
        page_number=1,
        section_name="A",
        heading_path="Doc > A",
        score=0.8,
    )


def _build_answer(metrics: MetricsCollector) -> AnswerGenerator:
    search = MagicMock()
    search.search.return_value = [_candidate(0.8)]
    reranker = MagicMock()
    reranker.rerank.return_value = [_candidate(0.8)]
    context = MagicMock()
    context.build.return_value = ContextWindow(
        context_text="[1] Doc > A\ncontent",
        citations=(_citation(),),
    )
    prompt = MagicMock()
    prompt.build_rag_prompt.return_value = "PROMPT"
    ollama = MagicMock()
    ollama.complete.return_value = "Answer [1]."
    return AnswerGenerator(
        hybrid_search=search,
        reranker=reranker,
        context_builder=context,
        ollama_client=ollama,
        prompt_template=prompt,
        audit_service=MagicMock(),
        metrics=metrics,
    )


def test_concurrent_answers_all_succeed() -> None:
    metrics = MetricsCollector()
    generator = _build_answer(metrics)
    n_requests = 100

    def _run(i: int) -> bool:
        result = generator.answer(f"q{i}", user_id=i)
        return not result.fallback_used

    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(_run, range(n_requests)))

    assert all(results)
    assert metrics.get_snapshot()[SEARCH_TOTAL] == n_requests


def test_metrics_no_lost_updates_under_load() -> None:
    metrics = MetricsCollector()
    n_threads = 32
    increments_each = 250

    def _bump() -> None:
        for _ in range(increments_each):
            metrics.increment(SEARCH_TOTAL)

    with ThreadPoolExecutor(max_workers=n_threads) as pool:
        list(pool.map(lambda _: _bump(), range(n_threads)))

    assert metrics.get_snapshot()[SEARCH_TOTAL] == n_threads * increments_each


def test_snapshot_is_consistent_during_concurrent_writes() -> None:
    metrics = MetricsCollector()
    generator = _build_answer(metrics)

    def _query(i: int) -> int:
        generator.answer(f"q{i}", user_id=i)
        # Reading a snapshot mid-load must never raise and must be a dict
        return metrics.get_snapshot()[SEARCH_TOTAL]

    with ThreadPoolExecutor(max_workers=8) as pool:
        observed = list(pool.map(_query, range(50)))

    # Every observed value must be within valid bounds.
    assert all(0 <= v <= 50 for v in observed)
    assert metrics.get_snapshot()[SEARCH_TOTAL] == 50
