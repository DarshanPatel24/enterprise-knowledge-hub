"""Vector store abstraction over Qdrant.

Encapsulates collection management and upsert/search/delete operations so
higher layers depend on a stable interface rather than Qdrant specifics.
Security filtering (classification + ACL) is applied as Qdrant payload
filters so it runs during candidate selection, not after retrieval.
"""

from __future__ import annotations

from dataclasses import dataclass

from qdrant_client import QdrantClient, models

from app.config import Settings, get_settings
from app.core.logger import get_logger
from app.core.retry import retry_with_backoff

logger = get_logger(__name__)


@dataclass(frozen=True)
class VectorHit:
    """A single retrieval hit from the vector store."""

    chunk_id: str
    score: float
    payload: dict[str, object]


class VectorStore:
    """Abstraction over the Qdrant collection used for chunk retrieval."""

    def __init__(self, client: QdrantClient, settings: Settings | None = None) -> None:
        self._client = client
        self._settings = settings or get_settings()
        self._collection = self._settings.qdrant_collection
        self._dim = self._settings.embedding_dim
        self._max_retry = self._settings.max_retry_attempts
        self._retry_delay = self._settings.retry_base_delay_seconds

    def ensure_collection(self) -> None:
        """Create the collection and payload indexes if they do not exist."""
        existing = {c.name for c in self._client.get_collections().collections}
        if self._collection in existing:
            return
        self._client.create_collection(
            collection_name=self._collection,
            vectors_config=models.VectorParams(
                size=self._dim, distance=models.Distance.COSINE
            ),
        )
        for field_name, schema in (
            ("document_id", models.PayloadSchemaType.INTEGER),
            ("classification", models.PayloadSchemaType.KEYWORD),
            ("acl_roles", models.PayloadSchemaType.KEYWORD),
        ):
            self._client.create_payload_index(
                collection_name=self._collection,
                field_name=field_name,
                field_schema=schema,
            )
        logger.info("qdrant_collection_created", collection=self._collection, dim=self._dim)

    def upsert(
        self,
        chunk_id: str,
        vector: list[float],
        payload: dict[str, object],
    ) -> None:
        """Upsert a single chunk vector with payload (idempotent by id)."""
        def _upsert() -> None:
            self._client.upsert(
                collection_name=self._collection,
                points=[models.PointStruct(id=chunk_id, vector=vector, payload=payload)],
            )
        retry_with_backoff(
            _upsert,
            max_attempts=self._max_retry,
            base_delay=self._retry_delay,
            operation="qdrant_upsert",
        )

    def delete_by_document(self, document_id: int) -> None:
        """Delete all chunk vectors belonging to a document."""
        self._client.delete(
            collection_name=self._collection,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="document_id",
                            match=models.MatchValue(value=document_id),
                        )
                    ]
                )
            ),
        )

    def list_all_ids(self) -> list[str]:
        """Return every point id in the collection (for reconciliation)."""
        ids: list[str] = []
        offset: object | None = None
        while True:
            points, offset = self._client.scroll(
                collection_name=self._collection,
                limit=1000,
                offset=offset,
                with_payload=False,
                with_vectors=False,
            )
            ids.extend(str(point.id) for point in points)
            if offset is None:
                break
        return ids

    def delete_points(self, ids: list[str]) -> None:
        """Delete specific points by id (no-op for an empty list)."""
        if not ids:
            return
        self._client.delete(
            collection_name=self._collection,
            points_selector=models.PointIdsList(points=list(ids)),
        )

    def search(
        self,
        vector: list[float],
        *,
        allowed_roles: list[str] | None,
        allowed_classifications: list[str] | None,
        limit: int = 50,
    ) -> list[VectorHit]:
        """Search with optional security pre-filtering at the store level.

        Passing ``None`` for a filter omits that constraint entirely (used by
        the anonymous chat path); passing a list restricts to those values.
        """
        conditions: list[models.FieldCondition] = []
        if allowed_classifications is not None:
            conditions.append(
                models.FieldCondition(
                    key="classification",
                    match=models.MatchAny(any=allowed_classifications),
                )
            )
        if allowed_roles is not None:
            conditions.append(
                models.FieldCondition(
                    key="acl_roles",
                    match=models.MatchAny(any=allowed_roles),
                )
            )
        query_filter = models.Filter(must=conditions) if conditions else None

        def _search() -> list[VectorHit]:
            results = self._client.search(
                collection_name=self._collection,
                query_vector=vector,
                query_filter=query_filter,
                limit=limit,
                with_payload=True,
            )
            return [
                VectorHit(
                    chunk_id=str(point.id),
                    score=float(point.score),
                    payload=dict(point.payload or {}),
                )
                for point in results
            ]

        return retry_with_backoff(
            _search,
            max_attempts=self._max_retry,
            base_delay=self._retry_delay,
            operation="qdrant_search",
        )
