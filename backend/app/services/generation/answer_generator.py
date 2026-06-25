"""Answer generation orchestrator (the Q&A engine entry point).

Coordinates the retrieval and generation planes for a single query: hybrid
retrieval -> reranking -> context assembly -> grounded local generation, with
citation and confidence packaging. Every query is audited. When no authorized
evidence is found, the exact mandated fallback is returned without invoking the
model.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.logger import get_logger
from app.core.metrics import SEARCH_FALLBACK, SEARCH_TOTAL, MetricsCollector
from app.services.generation.ollama_client import OllamaClient
from app.services.generation.prompt_template import FALLBACK_RESPONSE, PromptTemplate
from app.services.retrieval.context_builder import Citation, ContextBuilder
from app.services.retrieval.hybrid_search import HybridSearchService
from app.services.retrieval.reranker import Reranker
from app.services.security.audit_service import AuditService

logger = get_logger(__name__)


@dataclass(frozen=True)
class AnswerResult:
    """A grounded answer with its citations and confidence."""

    answer: str
    citations: tuple[Citation, ...]
    confidence: float
    fallback_used: bool


class AnswerGenerator:
    """Runs the end-to-end retrieval + generation pipeline for a query."""

    def __init__(
        self,
        *,
        hybrid_search: HybridSearchService,
        reranker: Reranker,
        context_builder: ContextBuilder,
        ollama_client: OllamaClient,
        prompt_template: PromptTemplate,
        audit_service: AuditService,
        metrics: MetricsCollector | None = None,
    ) -> None:
        self._search = hybrid_search
        self._reranker = reranker
        self._context = context_builder
        self._ollama = ollama_client
        self._prompt = prompt_template
        self._audit = audit_service
        self._metrics = metrics

    def answer(self, query: str, *, user_id: int, top_k: int = 10) -> AnswerResult:
        """Produce a grounded answer for a query, or the mandated fallback."""
        self._audit.log_search(user_id=user_id, query_summary=query[:200])

        candidates = self._search.search(query, user_id=user_id, top_k=top_k)
        if not candidates:
            logger.info("answer_fallback_no_candidates", user_id=user_id)
            if self._metrics:
                self._metrics.increment(SEARCH_TOTAL)
                self._metrics.increment(SEARCH_FALLBACK)
            return AnswerResult(
                answer=FALLBACK_RESPONSE,
                citations=(),
                confidence=0.0,
                fallback_used=True,
            )

        reranked = self._reranker.rerank(query, candidates)
        context_window = self._context.build(reranked)
        prompt = self._prompt.build_rag_prompt(query, context_window)
        answer_text = self._ollama.complete(prompt)

        confidence = min(1.0, max(0.0, reranked[0].score)) if reranked else 0.0
        fallback_used = answer_text.strip() == FALLBACK_RESPONSE
        logger.info(
            "answer_complete",
            user_id=user_id,
            citations=len(context_window.citations),
            fallback_used=fallback_used,
        )
        if self._metrics:
            self._metrics.increment(SEARCH_TOTAL)
            if fallback_used:
                self._metrics.increment(SEARCH_FALLBACK)
        return AnswerResult(
            answer=answer_text,
            citations=context_window.citations,
            confidence=0.0 if fallback_used else confidence,
            fallback_used=fallback_used,
        )
