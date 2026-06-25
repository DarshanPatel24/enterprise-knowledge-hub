"""End-to-end pipeline tests using in-memory stubs.

These exercise the full ingest -> retrieve -> answer flow with all external
systems (parser, embedder, vector store, Ollama, repositories) replaced by
in-memory stubs. They assert the cross-component orchestration contract end to
end without requiring SQL Server, Qdrant, or Ollama.

Run with: pytest -m e2e
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from app.core.metrics import (
    INGESTION_SUCCEEDED,
    INGESTION_TOTAL,
    SEARCH_FALLBACK,
    SEARCH_TOTAL,
    MetricsCollector,
)
from app.domain import Classification, DocumentStatus, SourceType
from app.domain.chunk import Chunk
from app.domain.document import Document
from app.domain.search import SearchCandidate
from app.services.generation.answer_generator import AnswerGenerator
from app.services.generation.prompt_template import FALLBACK_RESPONSE
from app.services.ingestion.ingestion_orchestrator import IngestionOrchestrator
from app.services.retrieval.context_builder import Citation, ContextWindow

pytestmark = pytest.mark.e2e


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
        content="enterprise policy content",
        token_count=3,
        classification=Classification.INTERNAL,
        acl_roles=("Admin",),
        content_hash="ch",
        embedding_model_version="bge-m3",
    )


def _candidate(score: float = 0.8) -> SearchCandidate:
    return SearchCandidate(
        chunk_id="c1",
        document_id=1,
        content="enterprise policy content",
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


def _build_ingestion(metrics: MetricsCollector) -> tuple[IngestionOrchestrator, dict]:
    embedder = MagicMock()
    embedder.model_version = "bge-m3"
    mocks = {
        "parser": MagicMock(),
        "chunker": MagicMock(),
        "embedder": embedder,
        "doc_repo": MagicMock(),
        "chunk_repo": MagicMock(),
        "job_repo": MagicMock(),
        "vector_store": MagicMock(),
        "audit": MagicMock(),
    }
    orchestrator = IngestionOrchestrator(
        parser=mocks["parser"],
        chunker=mocks["chunker"],
        embedder=mocks["embedder"],
        document_repository=mocks["doc_repo"],
        chunk_repository=mocks["chunk_repo"],
        job_repository=mocks["job_repo"],
        vector_store=mocks["vector_store"],
        audit_service=mocks["audit"],
        metrics=metrics,
    )
    return orchestrator, mocks


def _build_answer(metrics: MetricsCollector) -> tuple[AnswerGenerator, dict]:
    mocks = {
        "search": MagicMock(),
        "reranker": MagicMock(),
        "context": MagicMock(),
        "ollama": MagicMock(),
        "prompt": MagicMock(),
        "audit": MagicMock(),
    }
    generator = AnswerGenerator(
        hybrid_search=mocks["search"],
        reranker=mocks["reranker"],
        context_builder=mocks["context"],
        ollama_client=mocks["ollama"],
        prompt_template=mocks["prompt"],
        audit_service=mocks["audit"],
        metrics=metrics,
    )
    return generator, mocks


def test_e2e_ingest_then_answer_records_metrics(tmp_path: Path) -> None:
    metrics = MetricsCollector()

    # --- Ingest ---------------------------------------------------------- #
    source = tmp_path / "policy.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")
    ingestion, im = _build_ingestion(metrics)
    im["doc_repo"].get_by_source_locator.return_value = None
    im["doc_repo"].upsert.return_value = _document(
        1, DocumentStatus.PROCESSING, str(source)
    )
    im["job_repo"].create.return_value = 10
    im["parser"].parse.return_value = MagicMock()
    im["chunker"].chunk_document.return_value = [_chunk("c1", 1)]
    im["embedder"].embed_batch.return_value = [[0.1, 0.2, 0.3]]

    document_id = ingestion.ingest_file(
        source,
        title="Doc",
        classification=Classification.INTERNAL,
        acl_role_names=("Admin",),
        acl_role_ids=(1,),
        source_type=SourceType.UPLOAD,
        user_id=99,
    )
    assert document_id == 1

    # --- Answer ---------------------------------------------------------- #
    answer_gen, am = _build_answer(metrics)
    am["search"].search.return_value = [_candidate(0.8)]
    am["reranker"].rerank.return_value = [_candidate(0.8)]
    am["context"].build.return_value = ContextWindow(
        context_text="[1] Doc > A\nenterprise policy content",
        citations=(_citation(),),
    )
    am["prompt"].build_rag_prompt.return_value = "PROMPT"
    am["ollama"].complete.return_value = "Grounded answer [1]."

    result = answer_gen.answer("what is the policy?", user_id=99, top_k=5)
    assert result.fallback_used is False
    assert len(result.citations) == 1

    snap = metrics.get_snapshot()
    assert snap[INGESTION_TOTAL] == 1
    assert snap[INGESTION_SUCCEEDED] == 1
    assert snap[SEARCH_TOTAL] == 1
    assert snap[SEARCH_FALLBACK] == 0


def test_e2e_no_evidence_returns_mandated_fallback() -> None:
    metrics = MetricsCollector()
    answer_gen, am = _build_answer(metrics)
    am["search"].search.return_value = []

    result = answer_gen.answer("unknown topic", user_id=1)

    assert result.fallback_used is True
    assert result.answer == FALLBACK_RESPONSE
    assert result.citations == ()
    am["ollama"].complete.assert_not_called()

    snap = metrics.get_snapshot()
    assert snap[SEARCH_TOTAL] == 1
    assert snap[SEARCH_FALLBACK] == 1


def test_e2e_ingestion_failure_records_failed_metric(tmp_path: Path) -> None:
    metrics = MetricsCollector()
    source = tmp_path / "bad.csv"
    source.write_text("a\n", encoding="utf-8")
    ingestion, im = _build_ingestion(metrics)
    im["doc_repo"].get_by_source_locator.return_value = None
    im["doc_repo"].upsert.return_value = _document(
        2, DocumentStatus.PROCESSING, str(source)
    )
    im["job_repo"].create.return_value = 20
    im["parser"].parse.side_effect = RuntimeError("parse boom")

    with pytest.raises(Exception):
        ingestion.ingest_file(
            source,
            title="Doc",
            classification=Classification.INTERNAL,
            acl_role_names=("Admin",),
            acl_role_ids=(1,),
            source_type=SourceType.UPLOAD,
            user_id=1,
        )

    from app.core.metrics import INGESTION_FAILED

    snap = metrics.get_snapshot()
    assert snap[INGESTION_TOTAL] == 1
    assert snap[INGESTION_FAILED] == 1


def test_e2e_idempotent_reingest_is_skipped(tmp_path: Path) -> None:
    metrics = MetricsCollector()
    source = tmp_path / "dup.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")
    ingestion, im = _build_ingestion(metrics)
    # Existing already-INDEXED document with same locator and hash -> skip
    im["doc_repo"].get_by_source_locator.return_value = _document(
        3,
        DocumentStatus.INDEXED,
        str(source),
        content_hash=IngestionOrchestrator._hash_file(source),
    )

    document_id = ingestion.ingest_file(
        source,
        title="Doc",
        classification=Classification.INTERNAL,
        acl_role_names=("Admin",),
        acl_role_ids=(1,),
        source_type=SourceType.UPLOAD,
        user_id=1,
    )
    assert document_id == 3
    im["parser"].parse.assert_not_called()
    # Skipped path does not increment ingestion counters
    assert metrics.get_snapshot()[INGESTION_TOTAL] == 0


def test_e2e_confidence_reflects_rerank_top_score(tmp_path: Path) -> None:
    metrics = MetricsCollector()
    answer_gen, am = _build_answer(metrics)
    am["search"].search.return_value = [_candidate(0.92)]
    am["reranker"].rerank.return_value = [_candidate(0.92)]
    am["context"].build.return_value = ContextWindow(
        context_text="[1] Doc > A\nenterprise policy content",
        citations=(_citation(),),
    )
    am["prompt"].build_rag_prompt.return_value = "PROMPT"
    am["ollama"].complete.return_value = "Answer [1]."

    result = answer_gen.answer("q", user_id=1)
    assert result.confidence == pytest.approx(0.92)
