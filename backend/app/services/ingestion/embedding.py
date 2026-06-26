"""Local embedding service backed by BGE-M3.

Wraps the FlagEmbedding BGE-M3 model so the rest of the system depends on a
small, swappable interface. The model is loaded once per service instance and
reused across batches. All inference is local; no content leaves the host.
"""

from __future__ import annotations

from collections.abc import Sequence

from app.core.exceptions import InfrastructureError
from app.core.logger import get_logger

logger = get_logger(__name__)


class EmbeddingService:
    """Generates dense vectors for text using a local BGE-M3 model."""

    def __init__(
        self,
        *,
        model_name: str,
        batch_size: int,
        cache_dir: str | None = None,
        use_fp16: bool = False,
        embedding_dim: int = 1024,
        model: object | None = None,
    ) -> None:
        self._model_name = model_name
        self._batch_size = max(1, batch_size)
        self._cache_dir = cache_dir
        self._use_fp16 = use_fp16
        self._embedding_dim = embedding_dim
        self._model = model

    @property
    def model_version(self) -> str:
        """Identifier persisted with chunks for reproducibility."""
        return self._model_name

    @property
    def embedding_dim(self) -> int:
        """Dimension of produced vectors."""
        return self._embedding_dim

    def _ensure_model(self) -> object:
        if self._model is not None:
            return self._model
        try:
            from FlagEmbedding import BGEM3FlagModel  # type: ignore[import-untyped]
        except ImportError as exc:  # pragma: no cover - environment dependent
            raise InfrastructureError(
                "FlagEmbedding is not installed", details=str(exc)
            ) from exc
        logger.info("embedding_model_loading", model=self._model_name)
        try:
            self._model = BGEM3FlagModel(
                self._model_name,
                use_fp16=self._use_fp16,
                cache_dir=self._cache_dir,
            )
        except Exception as exc:  # pragma: no cover - environment dependent
            raise InfrastructureError(
                "Failed to load embedding model", details=str(exc)
            ) from exc
        return self._model

    def embed_batch(self, texts: Sequence[str]) -> list[list[float]]:
        """Return dense embeddings for the given texts (batched)."""
        if not texts:
            return []
        model = self._ensure_model()
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self._batch_size):
            batch = list(texts[start : start + self._batch_size])
            try:
                output = model.encode(batch, batch_size=self._batch_size)  # type: ignore[attr-defined]
            except Exception as exc:
                raise InfrastructureError(
                    "Embedding inference failed", details=str(exc)
                ) from exc
            dense = output["dense_vecs"] if isinstance(output, dict) else output
            vectors.extend([self._to_floats(vec) for vec in dense])
        return vectors

    def embed_one(self, text: str) -> list[float]:
        """Return the embedding for a single text."""
        result = self.embed_batch([text])
        return result[0] if result else []

    @staticmethod
    def _to_floats(vector: object) -> list[float]:
        tolist = getattr(vector, "tolist", None)
        if callable(tolist):
            return [float(v) for v in tolist()]
        return [float(v) for v in vector]  # type: ignore[union-attr]
