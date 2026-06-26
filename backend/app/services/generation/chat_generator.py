"""Chat answer generator (multi-turn, optionally multimodal).

Coordinates the same grounded retrieval pipeline as :class:`AnswerGenerator`
(hybrid retrieval -> rerank -> context assembly -> grounded local generation)
but for a conversational, technical-support style interaction. Supports prior
conversation turns and an optional screenshot passed to a local vision-language
model. Generation remains grounded: when no authorized evidence is found, the
exact mandated fallback is returned without invoking the model.
"""

from __future__ import annotations

from app.core.logger import get_logger
from app.core.metrics import SEARCH_FALLBACK, SEARCH_TOTAL, MetricsCollector
from app.services.generation.answer_generator import AnswerResult
from app.services.generation.ollama_client import OllamaClient
from app.services.generation.prompt_template import FALLBACK_RESPONSE, PromptTemplate
from app.services.retrieval.context_builder import ContextBuilder
from app.services.retrieval.hybrid_search import HybridSearchService
from app.services.retrieval.reranker import Reranker
from app.services.security.audit_service import AuditService

logger = get_logger(__name__)


class ChatGenerator:
    """Runs grounded retrieval + multimodal generation for a chat turn."""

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
        vision_ollama_client: OllamaClient | None = None,
    ) -> None:
        self._search = hybrid_search
        self._reranker = reranker
        self._context = context_builder
        # Text-only turns use the (fast) text model; image turns use the
        # vision model. When no separate vision client is supplied, the text
        # client is used for both (back-compatible default).
        self._ollama = ollama_client
        self._vision = vision_ollama_client or ollama_client
        self._prompt = prompt_template
        self._audit = audit_service
        self._metrics = metrics

    def answer(
        self,
        message: str,
        *,
        user_id: int | None,
        history: list[tuple[str, str]],
        image_b64: str | None = None,
        top_k: int = 10,
    ) -> AnswerResult:
        """Produce a grounded chat answer, or the mandated fallback.

        ``user_id`` is ``None`` for anonymous (chat-only) requests, in which
        case retrieval runs without RBAC/classification filtering.
        """
        self._audit.log_search(user_id=user_id, query_summary=message[:200])

        candidates = self._search.search(message, user_id=user_id, top_k=top_k)
        if not candidates:
            logger.info("chat_fallback_no_candidates", user_id=user_id)
            if self._metrics:
                self._metrics.increment(SEARCH_TOTAL)
                self._metrics.increment(SEARCH_FALLBACK)
            return AnswerResult(
                answer=FALLBACK_RESPONSE,
                citations=(),
                confidence=0.0,
                fallback_used=True,
            )

        reranked = self._reranker.rerank(message, candidates)
        context_window = self._context.build(reranked)
        has_image = bool(image_b64)
        prompt = self._prompt.build_chat_prompt(
            message, history, context_window, has_image=has_image
        )
        # Route to the vision-language model only when an image is attached.
        # Using the heavier vision model for plain text needlessly loads it and
        # can make the first response appear to hang.
        if has_image:
            answer_text = self._vision.complete_multimodal(prompt, [image_b64])
        else:
            answer_text = self._ollama.complete(prompt)

        confidence = min(1.0, max(0.0, reranked[0].score)) if reranked else 0.0
        fallback_used = answer_text.strip() == FALLBACK_RESPONSE
        logger.info(
            "chat_answer_complete",
            user_id=user_id,
            citations=len(context_window.citations),
            has_image=has_image,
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
