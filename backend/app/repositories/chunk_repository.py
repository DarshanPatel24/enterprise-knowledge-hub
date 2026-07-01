"""Chunk repository: persistence and lexical (BM25) retrieval.

BM25-style retrieval uses SQL Server full-text search via CONTAINS with a
parameterized search term. Security pre-filtering (classification + ACL) is
applied directly in the query so unauthorized chunks are never candidates.
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import bindparam, text
from sqlalchemy.exc import ProgrammingError as SAProgrammingError
from sqlalchemy.orm import Session

from app.core.logger import get_logger
from app.data.sql.models import ChunkACLModel, ChunkModel, DocumentModel
from app.domain import Classification, DocumentStatus
from app.domain.chunk import Chunk

logger = get_logger(__name__)


class ChunkRepository:
    """Read/write access to chunk records and lexical retrieval."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_document(self, document_id: int) -> list[Chunk]:
        """Return all chunks for a document."""
        models = (
            self._session.query(ChunkModel)
            .filter(ChunkModel.document_id == document_id)
            .all()
        )
        return [self._to_domain(m) for m in models]

    def upsert_batch(self, chunks: Iterable[Chunk]) -> None:
        """Insert or update chunks by id (idempotent)."""
        for chunk in chunks:
            model = self._session.get(ChunkModel, chunk.id)
            if model is None:
                model = ChunkModel(id=chunk.id)
                self._session.add(model)
            model.document_id = chunk.document_id
            model.section_name = chunk.section_name
            model.page_number = chunk.page_number
            model.heading_path = chunk.heading_path
            model.hierarchy_level = chunk.hierarchy_level
            model.parent_chunk_id = chunk.parent_chunk_id
            model.content = chunk.content
            model.token_count = chunk.token_count
            model.classification = chunk.classification.value
            model.content_hash = chunk.content_hash
            model.embedding_model_version = chunk.embedding_model_version
        self._session.flush()

    def set_acl(self, chunk_id: str, role_ids: Iterable[int]) -> None:
        """Replace the ACL role set for a chunk."""
        self._session.query(ChunkACLModel).filter(
            ChunkACLModel.chunk_id == chunk_id
        ).delete()
        for role_id in role_ids:
            self._session.add(ChunkACLModel(chunk_id=chunk_id, role_id=role_id))
        self._session.flush()

    def delete_by_document(self, document_id: int) -> None:
        """Delete all chunks (and their ACLs) for a document."""
        chunk_ids = [
            row[0]
            for row in self._session.query(ChunkModel.id)
            .filter(ChunkModel.document_id == document_id)
            .all()
        ]
        if chunk_ids:
            self._session.query(ChunkACLModel).filter(
                ChunkACLModel.chunk_id.in_(chunk_ids)
            ).delete(synchronize_session=False)
            self._session.query(ChunkModel).filter(
                ChunkModel.document_id == document_id
            ).delete(synchronize_session=False)
            self._session.flush()

    def bm25_search(
        self,
        query: str,
        *,
        allowed_role_ids: list[int] | None,
        allowed_classifications: list[str] | None,
        limit: int = 50,
    ) -> list[Chunk]:
        """Full-text lexical retrieval with optional security pre-filtering.

        Uses SQL Server CONTAINS for full-text matching. All values are bound
        parameters. Passing ``None`` for a filter omits that constraint (the
        anonymous chat path); passing an empty list means no access and returns
        no candidates.
        """
        if allowed_role_ids is not None and not allowed_role_ids:
            return []
        if allowed_classifications is not None and not allowed_classifications:
            return []

        where_clauses = ["CONTAINS(c.content, :query)"]
        # SQL Server CONTAINS requires a valid full-text search condition.
        # Wrapping the query in double-quotes makes it a phrase search, which
        # accepts any natural language input including stop words ("are", "the",
        # etc.) that are otherwise rejected with error 7630.
        ft_query = '"' + query.replace('"', ' ') + '"'
        params: dict[str, object] = {"limit": limit, "query": ft_query}
        binds = []
        if allowed_classifications is not None:
            where_clauses.append("c.classification IN :classifications")
            params["classifications"] = allowed_classifications
            binds.append(bindparam("classifications", expanding=True))
        if allowed_role_ids is not None:
            where_clauses.append(
                "EXISTS ("
                "SELECT 1 FROM dbo.ChunkACL AS a "
                "WHERE a.chunk_id = c.id AND a.role_id IN :role_ids"
                ")"
            )
            params["role_ids"] = allowed_role_ids
            binds.append(bindparam("role_ids", expanding=True))

        # All fragments in where_clauses are static literals and every value is
        # passed as a bound parameter; nothing user-supplied is interpolated.
        joined = " AND ".join(where_clauses)
        sql = f"SELECT TOP (:limit) c.id FROM dbo.Chunks AS c WHERE {joined}"  # noqa: S608
        stmt = text(sql)
        if binds:
            stmt = stmt.bindparams(*binds)
        try:
            rows = self._session.execute(stmt, params).all()
        except SAProgrammingError as exc:
            orig = str(exc.orig)
            # 7601: FTS catalog/index missing on dbo.Chunks.
            # 7630: Invalid full-text search condition (e.g. stop-word-only query).
            # Both are non-fatal: degrade gracefully so dense retrieval still
            # answers. Run scripts/setup_db.sql to enable the FTS index.
            if "7601" in orig or "7630" in orig:
                logger.warning(
                    "bm25_search_fts_unavailable",
                    hint=(
                        "Full-text search failed (error in condition or missing index). "
                        "Run scripts/setup_db.sql to enable BM25 retrieval."
                    ),
                )
                return []
            raise
        chunk_ids = [row[0] for row in rows]
        if not chunk_ids:
            return []
        models = (
            self._session.query(ChunkModel)
            .filter(ChunkModel.id.in_(chunk_ids))
            .all()
        )
        return [self._to_domain(m) for m in models]

    def list_all_ids(self) -> list[str]:
        """Return ids of all chunks whose document is not soft-deleted."""
        rows = (
            self._session.query(ChunkModel.id)
            .join(DocumentModel, ChunkModel.document_id == DocumentModel.id)
            .filter(DocumentModel.status != DocumentStatus.DELETED.value)
            .all()
        )
        return [row[0] for row in rows]

    def _to_domain(self, model: ChunkModel) -> Chunk:
        return Chunk(
            id=model.id,
            document_id=model.document_id,
            section_name=model.section_name,
            page_number=model.page_number,
            heading_path=model.heading_path,
            hierarchy_level=model.hierarchy_level,
            parent_chunk_id=model.parent_chunk_id,
            content=model.content,
            token_count=model.token_count,
            classification=Classification(model.classification),
            content_hash=model.content_hash,
            embedding_model_version=model.embedding_model_version,
        )
