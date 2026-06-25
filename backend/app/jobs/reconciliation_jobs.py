"""SQL <-> Qdrant reconciliation job.

Keeps the vector store consistent with the system of record. Qdrant is a
retrieval projection of SQL, so vectors with no corresponding active chunk are
removed. Chunks present in SQL but missing from Qdrant are reported only (no
automatic re-embedding) so remediation stays an explicit, auditable action.
"""

from __future__ import annotations

from app.config import Settings
from app.core.logger import get_logger
from app.data.sql.connection import session_scope
from app.data.vector.vector_store import VectorStore
from app.repositories.chunk_repository import ChunkRepository

logger = get_logger(__name__)


def reconcile_sql_qdrant(
    *,
    settings: Settings,
    vector_store: VectorStore,
) -> None:
    """Delete orphan Qdrant vectors and report SQL chunks missing vectors."""
    with session_scope() as session:
        chunk_repo = ChunkRepository(session)
        sql_ids = set(chunk_repo.list_all_ids())

    qdrant_ids = set(vector_store.list_all_ids())

    orphan_vectors = qdrant_ids - sql_ids
    missing_vectors = sql_ids - qdrant_ids

    if orphan_vectors:
        vector_store.delete_points(list(orphan_vectors))
        logger.info("reconcile_deleted_orphan_vectors", count=len(orphan_vectors))

    if missing_vectors:
        logger.warning(
            "reconcile_chunks_missing_vectors", count=len(missing_vectors)
        )

    logger.info(
        "reconcile_complete",
        sql_chunks=len(sql_ids),
        qdrant_vectors=len(qdrant_ids),
        orphan_vectors=len(orphan_vectors),
        missing_vectors=len(missing_vectors),
    )
