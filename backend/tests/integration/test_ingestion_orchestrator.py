"""Integration tests for the ingestion orchestrator pipeline.

External systems (parser, embedder, repositories, vector store, audit) are
replaced with mocks so these tests assert the orchestration contract: call
order, idempotent skipping, dual-store consistency, and failure handling.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from app.core.exceptions import RepositoryError
from app.domain import Classification, DocumentStatus, SourceType
from app.domain.chunk import Chunk
from app.domain.document import Document
from app.services.ingestion.ingestion_orchestrator import IngestionOrchestrator


def _document(
    document_id: int,
    status: DocumentStatus,
    locator: str,
    content_hash: str = "hash",
) -> Document:
    now = datetime.now(UTC)
    return Document(
        id=document_id,
        title="Doc",
        source_type=SourceType.UPLOAD,
        source_locator=locator,
        mime_type="text/csv",
        classification=Classification.INTERNAL,
        content_hash=content_hash,
        status=status,
        embedding_model_version="bge-m3",
        created_at=now,
        modified_at=now,
        indexed_at=None,
    )


def _chunk(chunk_id: str, document_id: int) -> Chunk:
    return Chunk(
        id=chunk_id,
        document_id=document_id,
        section_name="A",
        page_number=1,
        heading_path="Doc > A",
        hierarchy_level=1,
        parent_chunk_id=None,
        content="content",
        token_count=2,
        classification=Classification.INTERNAL,
        acl_roles=("Admin",),
        content_hash="ch",
        embedding_model_version="bge-m3",
    )


@pytest.fixture
def mocks() -> dict[str, MagicMock]:
    embedder = MagicMock()
    embedder.model_version = "bge-m3"
    return {
        "parser": MagicMock(),
        "chunker": MagicMock(),
        "embedder": embedder,
        "doc_repo": MagicMock(),
        "chunk_repo": MagicMock(),
        "job_repo": MagicMock(),
        "vector_store": MagicMock(),
        "audit": MagicMock(),
    }


def _build(mocks: dict[str, MagicMock]) -> IngestionOrchestrator:
    return IngestionOrchestrator(
        parser=mocks["parser"],
        chunker=mocks["chunker"],
        embedder=mocks["embedder"],
        document_repository=mocks["doc_repo"],
        chunk_repository=mocks["chunk_repo"],
        job_repository=mocks["job_repo"],
        vector_store=mocks["vector_store"],
        audit_service=mocks["audit"],
    )


def _source_file(tmp_path: Path) -> Path:
    path = tmp_path / "input.csv"
    path.write_text("a,b\n1,2\n", encoding="utf-8")
    return path


def test_happy_path_runs_full_pipeline(tmp_path: Path, mocks: dict[str, MagicMock]) -> None:
    source = _source_file(tmp_path)
    mocks["doc_repo"].get_by_source_locator.return_value = None
    mocks["doc_repo"].upsert.return_value = _document(7, DocumentStatus.PROCESSING, str(source))
    mocks["job_repo"].create.return_value = 11
    mocks["parser"].parse.return_value = MagicMock()
    mocks["chunker"].chunk_document.return_value = [_chunk("c1", 7)]
    mocks["embedder"].embed_batch.return_value = [[0.1, 0.2, 0.3]]

    orchestrator = _build(mocks)
    result = orchestrator.ingest_file(
        source,
        title="Doc",
        classification=Classification.INTERNAL,
        acl_role_names=("Admin",),
        acl_role_ids=(1,),
        source_type=SourceType.UPLOAD,
        user_id=99,
    )

    assert result == 7
    mocks["parser"].parse.assert_called_once()
    mocks["chunker"].chunk_document.assert_called_once()
    mocks["embedder"].embed_batch.assert_called_once()
    mocks["chunk_repo"].upsert_batch.assert_called_once()
    mocks["vector_store"].upsert.assert_called_once()
    mocks["chunk_repo"].set_acl.assert_called_once_with("c1", (1,))
    mocks["job_repo"].mark_succeeded.assert_called_once_with(11)
    mocks["audit"].log_ingest.assert_called_once()
    # Final document upsert sets INDEXED status.
    final_doc = mocks["doc_repo"].upsert.call_args_list[-1].args[0]
    assert final_doc.status is DocumentStatus.INDEXED


def test_unchanged_document_is_skipped(tmp_path: Path, mocks: dict[str, MagicMock]) -> None:
    source = _source_file(tmp_path)
    existing = _document(
        5,
        DocumentStatus.INDEXED,
        str(source),
        content_hash=IngestionOrchestrator._hash_file(source),
    )
    mocks["doc_repo"].get_by_source_locator.return_value = existing

    orchestrator = _build(mocks)
    result = orchestrator.ingest_file(
        source,
        classification=Classification.INTERNAL,
        acl_role_names=("Admin",),
        acl_role_ids=(1,),
    )

    assert result == 5
    mocks["doc_repo"].upsert.assert_not_called()
    mocks["vector_store"].upsert.assert_not_called()
    mocks["job_repo"].create.assert_not_called()


def test_modified_document_replaces_stale_projection(
    tmp_path: Path, mocks: dict[str, MagicMock]
) -> None:
    source = _source_file(tmp_path)
    existing = _document(5, DocumentStatus.INDEXED, str(source), content_hash="stale-hash")
    mocks["doc_repo"].get_by_source_locator.return_value = existing
    mocks["doc_repo"].upsert.return_value = _document(
        5, DocumentStatus.PROCESSING, str(source)
    )
    mocks["job_repo"].create.return_value = 11
    mocks["parser"].parse.return_value = MagicMock()
    mocks["chunker"].chunk_document.return_value = [_chunk("c1", 5)]
    mocks["embedder"].embed_batch.return_value = [[0.1, 0.2, 0.3]]

    orchestrator = _build(mocks)
    result = orchestrator.ingest_file(
        source,
        classification=Classification.INTERNAL,
        acl_role_names=("Admin",),
        acl_role_ids=(1,),
    )

    assert result == 5
    # Stale chunks and vectors for the same document are removed before re-ingest.
    mocks["vector_store"].delete_by_document.assert_called_once_with(5)
    mocks["chunk_repo"].delete_by_document.assert_called_once_with(5)
    # Re-ingest reuses the same document row rather than creating a new one.
    reused_doc = mocks["doc_repo"].upsert.call_args_list[0].args[0]
    assert reused_doc.id == 5


def test_delete_removes_from_both_stores(mocks: dict[str, MagicMock]) -> None:
    doc = _document(3, DocumentStatus.INDEXED, "C:/docs/a.csv")
    mocks["doc_repo"].get_by_source_locator.return_value = doc

    orchestrator = _build(mocks)
    orchestrator.delete_file("C:/docs/a.csv", user_id=1)

    mocks["vector_store"].delete_by_document.assert_called_once_with(3)
    mocks["chunk_repo"].delete_by_document.assert_called_once_with(3)
    mocks["doc_repo"].soft_delete.assert_called_once_with(3)


def test_parse_failure_marks_document_and_job_failed(
    tmp_path: Path, mocks: dict[str, MagicMock]
) -> None:
    source = _source_file(tmp_path)
    mocks["doc_repo"].get_by_source_locator.return_value = None
    processing = _document(8, DocumentStatus.PROCESSING, str(source))
    mocks["doc_repo"].upsert.return_value = processing
    mocks["doc_repo"].get_by_id.return_value = processing
    mocks["job_repo"].create.return_value = 22
    mocks["parser"].parse.side_effect = ValueError("corrupt file")

    orchestrator = _build(mocks)
    with pytest.raises(RepositoryError):
        orchestrator.ingest_file(
            source,
            classification=Classification.INTERNAL,
            acl_role_names=("Admin",),
            acl_role_ids=(1,),
        )

    mocks["job_repo"].mark_failed.assert_called_once()
    failed_doc = mocks["doc_repo"].upsert.call_args_list[-1].args[0]
    assert failed_doc.status is DocumentStatus.FAILED
