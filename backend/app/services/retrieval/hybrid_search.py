"""Hybrid retrieval: dense + lexical retrieval fused with RRF.

Security pre-filtering (RBAC + classification) is resolved once and applied to
both the dense (Qdrant) and lexical (SQL BM25) candidate sources before any
fusion, so unauthorized chunks are never candidates. Reciprocal Rank Fusion
(RRF) combines the two ranked lists into a single ordered candidate set.
"""

from __future__ import annotations

from app.core.logger import get_logger
from app.data.vector.vector_store import VectorHit, VectorStore
from app.domain import Classification, SourceType
from app.domain.chunk import Chunk
from app.domain.document import Document
from app.domain.search import SearchCandidate
from app.repositories.chunk_repository import ChunkRepository
from app.repositories.document_repository import DocumentRepository
from app.services.ingestion.embedding import EmbeddingService
from app.services.security.rbac_service import RBACService

logger = get_logger(__name__)


class HybridSearchService:
    """Runs dense + lexical retrieval and fuses results with RRF."""

    def __init__(
        self,
        *,
        embedder: EmbeddingService,
        vector_store: VectorStore,
        chunk_repository: ChunkRepository,
        document_repository: DocumentRepository,
        rbac_service: RBACService,
        dense_limit: int = 50,
        bm25_limit: int = 50,
        rrf_k: int = 60,
    ) -> None:
        self._embedder = embedder
        self._vectors = vector_store
        self._chunks = chunk_repository
        self._documents = document_repository
        self._rbac = rbac_service
        self._dense_limit = dense_limit
        self._bm25_limit = bm25_limit
        self._rrf_k = rrf_k

    def search(
        self, query: str, *, user_id: int | None, top_k: int = 10
    ) -> list[SearchCandidate]:
        """Return the top_k fused candidates for a query.

        When ``user_id`` is ``None`` the request is anonymous and no RBAC or
        classification filtering is applied (chat-only deployment). When a
        ``user_id`` is supplied, security pre-filtering is resolved via the
        RBAC service and applied to both candidate sources.
        """
        if user_id is None:
            allowed_roles: list[str] | None = None
            allowed_role_ids: list[int] | None = None
            allowed_classifications: list[str] | None = None
        else:
            security = self._rbac.build_retrieval_filter(user_id)
            allowed_roles = list(security.role_names)
            allowed_role_ids = list(security.role_ids)
            allowed_classifications = list(security.allowed_classifications)

        query_vector = self._embedder.embed_one(query)
        dense_hits = self._vectors.search(
            query_vector,
            allowed_roles=allowed_roles,
            allowed_classifications=allowed_classifications,
            limit=self._dense_limit,
        )
        logger.info("hybrid_search_dense_done")
        bm25_chunks = self._chunks.bm25_search(
            query,
            allowed_role_ids=allowed_role_ids,
            allowed_classifications=allowed_classifications,
            limit=self._bm25_limit,
        )
        logger.info("hybrid_search_bm25_done")

        fused = self._rrf_fuse(dense_hits, bm25_chunks)
        if not fused:
            logger.info("hybrid_search_empty", user_id=user_id)
            return []

        meta = self._build_metadata(dense_hits, bm25_chunks)
        logger.info("hybrid_search_loading_documents")
        documents = self._load_documents(meta)
        logger.info("hybrid_search_documents_loaded")

        candidates: list[SearchCandidate] = []
        for chunk_id, score in fused[:top_k]:
            fields = meta.get(chunk_id)
            if fields is None:
                continue
            document = documents.get(fields["document_id"])
            candidates.append(self._to_candidate(chunk_id, score, fields, document))
        logger.info(
            "hybrid_search_complete",
            user_id=user_id,
            dense=len(dense_hits),
            bm25=len(bm25_chunks),
            returned=len(candidates),
        )
        return candidates

    def _rrf_fuse(
        self, dense: list[VectorHit], bm25: list[Chunk]
    ) -> list[tuple[str, float]]:
        """Fuse two ranked lists into one ordered list using RRF."""
        scores: dict[str, float] = {}
        for rank, hit in enumerate(dense):
            scores[hit.chunk_id] = scores.get(hit.chunk_id, 0.0) + 1.0 / (
                self._rrf_k + rank + 1
            )
        for rank, chunk in enumerate(bm25):
            scores[chunk.id] = scores.get(chunk.id, 0.0) + 1.0 / (
                self._rrf_k + rank + 1
            )
        return sorted(scores.items(), key=lambda item: item[1], reverse=True)

    def _build_metadata(
        self, dense: list[VectorHit], bm25: list[Chunk]
    ) -> dict[str, dict[str, object]]:
        """Index chunk metadata by chunk_id from both candidate sources."""
        meta: dict[str, dict[str, object]] = {}
        for chunk in bm25:
            meta[chunk.id] = {
                "document_id": chunk.document_id,
                "content": chunk.content,
                "section_name": chunk.section_name,
                "page_number": chunk.page_number,
                "heading_path": chunk.heading_path,
                "hierarchy_level": chunk.hierarchy_level,
                "parent_chunk_id": chunk.parent_chunk_id,
                "classification": chunk.classification.value,
                "title": "",
                "source_locator": "",
            }
        for hit in dense:
            if hit.chunk_id in meta:
                continue
            payload = hit.payload
            meta[hit.chunk_id] = {
                "document_id": int(payload.get("document_id", 0) or 0),
                "content": str(payload.get("content", "") or ""),
                "section_name": payload.get("section_name"),
                "page_number": payload.get("page_number"),
                "heading_path": payload.get("heading_path"),
                "hierarchy_level": int(payload.get("hierarchy_level", 0) or 0),
                "parent_chunk_id": payload.get("parent_chunk_id"),
                "classification": str(payload.get("classification", "") or ""),
                "title": str(payload.get("title", "") or ""),
                "source_locator": str(payload.get("source_locator", "") or ""),
            }
        return meta

    def _load_documents(
        self, meta: dict[str, dict[str, object]]
    ) -> dict[int, Document]:
        """Batch-load the documents referenced by the candidate metadata."""
        document_ids = {int(fields["document_id"]) for fields in meta.values()}
        documents: dict[int, Document] = {}
        for document_id in document_ids:
            if document_id <= 0:
                continue
            document = self._documents.get_by_id(document_id)
            if document is not None:
                documents[document_id] = document
        return documents

    @staticmethod
    def _to_candidate(
        chunk_id: str,
        score: float,
        fields: dict[str, object],
        document: Document | None,
    ) -> SearchCandidate:
        classification_value = (
            str(fields["classification"]) or Classification.INTERNAL.value
        )
        return SearchCandidate(
            chunk_id=chunk_id,
            document_id=int(fields["document_id"]),
            content=str(fields["content"]),
            score=score,
            section_name=fields["section_name"],  # type: ignore[arg-type]
            page_number=fields["page_number"],  # type: ignore[arg-type]
            heading_path=fields["heading_path"],  # type: ignore[arg-type]
            hierarchy_level=int(fields["hierarchy_level"]),
            parent_chunk_id=fields["parent_chunk_id"],  # type: ignore[arg-type]
            classification=Classification(classification_value),
            title=document.title if document else str(fields.get("title", "") or ""),
            source_locator=(
                document.source_locator
                if document
                else str(fields.get("source_locator", "") or "")
            ),
            source_type=document.source_type if document else SourceType.FILE,
        )
