"""Cross-encoder reranking of retrieval candidates.

When no reranker model is configured the reranker is a deterministic
passthrough that preserves the fused order and truncates to ``top_n``. When a
model is configured it is loaded lazily so the service never requires the
optional dependency at import time.
"""

from __future__ import annotations

from dataclasses import replace

from app.core.exceptions import InfrastructureError
from app.core.logger import get_logger
from app.domain.search import SearchCandidate

logger = get_logger(__name__)


class Reranker:
    """Reranks candidates with an optional cross-encoder model."""

    def __init__(self, *, model_name: str = "", top_n: int = 5) -> None:
        self._model_name = model_name
        self._top_n = max(1, top_n)
        self._model: object | None = None

    def rerank(
        self, query: str, candidates: list[SearchCandidate]
    ) -> list[SearchCandidate]:
        """Return the top_n candidates, reranked when a model is configured."""
        if not candidates:
            return []
        if not self._model_name:
            return candidates[: self._top_n]

        model = self._ensure_model()
        pairs = [(query, candidate.content) for candidate in candidates]
        try:
            scores = model.predict(pairs)  # type: ignore[attr-defined]
            rescored = [
                replace(candidate, score=float(score))
                for candidate, score in zip(candidates, scores, strict=True)
            ]
        except Exception as exc:
            raise InfrastructureError(
                "Reranker inference failed", details=str(exc)
            ) from exc
        rescored.sort(key=lambda candidate: candidate.score, reverse=True)
        return rescored[: self._top_n]

    def _ensure_model(self) -> object:
        if self._model is not None:
            return self._model
        try:
            from sentence_transformers import CrossEncoder  # type: ignore[import-untyped]
        except ImportError as exc:  # pragma: no cover - environment dependent
            raise InfrastructureError(
                "sentence-transformers is not installed", details=str(exc)
            ) from exc
        logger.info("reranker_model_loading", model=self._model_name)
        try:
            self._model = CrossEncoder(self._model_name)
        except Exception as exc:  # pragma: no cover - environment dependent
            raise InfrastructureError(
                "Failed to load reranker model", details=str(exc)
            ) from exc
        return self._model
