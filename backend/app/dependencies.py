"""Dependency injection providers.

Central composition root for FastAPI. Provides request-scoped database
sessions and constructs repositories and services with their dependencies.
External clients are resolved here so routes never instantiate them directly.
"""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.metrics import MetricsCollector
from app.core.security import Principal, extract_principal
from app.data.sql.connection import get_session_factory
from app.data.vector.qdrant_client import get_qdrant
from app.data.vector.vector_store import VectorStore
from app.repositories.audit_repository import AuditRepository
from app.repositories.chunk_repository import ChunkRepository
from app.repositories.crawl_job_repository import CrawlJobRepository
from app.repositories.document_repository import DocumentRepository
from app.repositories.failed_event_repository import FailedEventRepository
from app.repositories.folder_source_repository import FolderSourceRepository
from app.repositories.processing_job_repository import ProcessingJobRepository
from app.repositories.role_repository import RoleRepository
from app.repositories.user_repository import UserRepository
from app.repositories.website_source_repository import WebsiteSourceRepository
from app.services.generation.answer_generator import AnswerGenerator
from app.services.generation.chat_generator import ChatGenerator
from app.services.generation.ollama_client import OllamaClient
from app.services.generation.prompt_template import PromptTemplate
from app.services.ingestion.chunking import SemanticChunker
from app.services.ingestion.document_parser import ParserDispatcher
from app.services.ingestion.embedding import EmbeddingService
from app.services.ingestion.ingestion_orchestrator import IngestionOrchestrator
from app.services.ingestion.source_cleanup import SourceCleanupService
from app.services.retrieval.context_builder import ContextBuilder
from app.services.retrieval.hybrid_search import HybridSearchService
from app.services.retrieval.reranker import Reranker
from app.services.security.audit_service import AuditService
from app.services.security.rbac_service import RBACService


def get_app_settings() -> Settings:
    """Provide application settings."""
    return get_settings()


def get_db() -> Iterator[Session]:
    """Provide a request-scoped database session."""
    factory = get_session_factory()
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_vector_store() -> VectorStore:
    """Provide the vector store abstraction."""
    return VectorStore(client=get_qdrant())


def get_user_repository(session: Session = Depends(get_db)) -> UserRepository:
    """Provide the user repository."""
    return UserRepository(session)


def get_role_repository(session: Session = Depends(get_db)) -> RoleRepository:
    """Provide the role repository."""
    return RoleRepository(session)


def get_document_repository(session: Session = Depends(get_db)) -> DocumentRepository:
    """Provide the document repository."""
    return DocumentRepository(session)


def get_chunk_repository(session: Session = Depends(get_db)) -> ChunkRepository:
    """Provide the chunk repository."""
    return ChunkRepository(session)


def get_audit_repository(session: Session = Depends(get_db)) -> AuditRepository:
    """Provide the audit repository."""
    return AuditRepository(session)


def get_processing_job_repository(
    session: Session = Depends(get_db),
) -> ProcessingJobRepository:
    """Provide the processing job repository."""
    return ProcessingJobRepository(session)


def get_failed_event_repository(
    session: Session = Depends(get_db),
) -> FailedEventRepository:
    """Provide the dead-letter event repository."""
    return FailedEventRepository(session)


@lru_cache
def get_embedding_service() -> EmbeddingService:
    """Provide the embedding service as a process-wide singleton.

    The BGE-M3 model is expensive to load, so it is constructed once and shared
    across requests. The underlying model itself loads lazily on first use.
    """
    settings = get_settings()
    return EmbeddingService(
        model_name=settings.embedding_model,
        batch_size=settings.embedding_batch_size,
        cache_dir=settings.embedding_cache_dir,
        use_fp16=settings.embedding_use_fp16,
        embedding_dim=settings.embedding_dim,
    )


def get_parser_dispatcher() -> ParserDispatcher:
    """Provide the document parser dispatcher."""
    return ParserDispatcher()


def get_semantic_chunker(
    settings: Settings = Depends(get_app_settings),
) -> SemanticChunker:
    """Provide the semantic chunker."""
    return SemanticChunker(max_tokens_per_chunk=settings.max_tokens_per_chunk)


def get_rbac_service(
    user_repo: UserRepository = Depends(get_user_repository),
    role_repo: RoleRepository = Depends(get_role_repository),
) -> RBACService:
    """Provide the RBAC service."""
    return RBACService(user_repository=user_repo, role_repository=role_repo)


def get_audit_service(
    audit_repo: AuditRepository = Depends(get_audit_repository),
) -> AuditService:
    """Provide the audit service."""
    return AuditService(audit_repository=audit_repo)


def get_ingestion_orchestrator(
    parser: ParserDispatcher = Depends(get_parser_dispatcher),
    chunker: SemanticChunker = Depends(get_semantic_chunker),
    embedder: EmbeddingService = Depends(get_embedding_service),
    document_repo: DocumentRepository = Depends(get_document_repository),
    chunk_repo: ChunkRepository = Depends(get_chunk_repository),
    job_repo: ProcessingJobRepository = Depends(get_processing_job_repository),
    vector_store: VectorStore = Depends(get_vector_store),
    audit_service: AuditService = Depends(get_audit_service),
) -> IngestionOrchestrator:
    """Provide the ingestion orchestrator with all pipeline dependencies."""
    return IngestionOrchestrator(
        parser=parser,
        chunker=chunker,
        embedder=embedder,
        document_repository=document_repo,
        chunk_repository=chunk_repo,
        job_repository=job_repo,
        vector_store=vector_store,
        audit_service=audit_service,
    )


def get_website_source_repository(
    session: Session = Depends(get_db),
) -> WebsiteSourceRepository:
    """Provide the website source repository."""
    return WebsiteSourceRepository(session)


def get_crawl_job_repository(
    session: Session = Depends(get_db),
) -> CrawlJobRepository:
    """Provide the crawl job repository."""
    return CrawlJobRepository(session)


def get_folder_source_repository(
    session: Session = Depends(get_db),
) -> FolderSourceRepository:
    """Provide the folder source repository."""
    return FolderSourceRepository(session)


def get_source_cleanup_service(
    document_repo: DocumentRepository = Depends(get_document_repository),
    chunk_repo: ChunkRepository = Depends(get_chunk_repository),
    vector_store: VectorStore = Depends(get_vector_store),
    website_source_repo: WebsiteSourceRepository = Depends(
        get_website_source_repository
    ),
    audit_service: AuditService = Depends(get_audit_service),
) -> SourceCleanupService:
    """Provide the source cleanup service (hard-delete cascade)."""
    return SourceCleanupService(
        document_repository=document_repo,
        chunk_repository=chunk_repo,
        vector_store=vector_store,
        website_source_repository=website_source_repo,
        audit_service=audit_service,
    )


def get_hybrid_search_service(
    embedder: EmbeddingService = Depends(get_embedding_service),
    vector_store: VectorStore = Depends(get_vector_store),
    chunk_repo: ChunkRepository = Depends(get_chunk_repository),
    document_repo: DocumentRepository = Depends(get_document_repository),
    rbac_service: RBACService = Depends(get_rbac_service),
    settings: Settings = Depends(get_app_settings),
) -> HybridSearchService:
    """Provide the hybrid retrieval service."""
    return HybridSearchService(
        embedder=embedder,
        vector_store=vector_store,
        chunk_repository=chunk_repo,
        document_repository=document_repo,
        rbac_service=rbac_service,
        dense_limit=settings.retrieval_dense_limit,
        bm25_limit=settings.retrieval_bm25_limit,
        rrf_k=settings.retrieval_rrf_k,
    )


def get_reranker(settings: Settings = Depends(get_app_settings)) -> Reranker:
    """Provide the reranker (passthrough unless a model is configured)."""
    return Reranker(model_name=settings.reranker_model, top_n=settings.reranker_top_n)


def get_context_builder(
    settings: Settings = Depends(get_app_settings),
) -> ContextBuilder:
    """Provide the context window builder."""
    return ContextBuilder(max_context_tokens=settings.context_max_tokens)


def get_ollama_client(settings: Settings = Depends(get_app_settings)) -> OllamaClient:
    """Provide the local Ollama client."""
    return OllamaClient(
        base_url=settings.ollama_base_url,
        model=settings.ollama_model,
        timeout_seconds=settings.ollama_timeout_seconds,
        max_retry_attempts=settings.max_retry_attempts,
        retry_base_delay=settings.retry_base_delay_seconds,
        temperature=settings.llm_temperature,
        top_p=settings.llm_top_p,
        top_k=settings.llm_top_k,
        num_predict=settings.llm_num_predict,
        repeat_penalty=settings.llm_repeat_penalty,
        seed=settings.llm_seed,
        keep_alive=settings.ollama_keep_alive,
    )


def get_vision_ollama_client(
    settings: Settings = Depends(get_app_settings),
) -> OllamaClient:
    """Provide the local Ollama client configured with the vision model."""
    return OllamaClient(
        base_url=settings.ollama_base_url,
        model=settings.ollama_vision_model,
        timeout_seconds=settings.ollama_timeout_seconds,
        max_retry_attempts=settings.max_retry_attempts,
        retry_base_delay=settings.retry_base_delay_seconds,
        temperature=settings.llm_temperature,
        top_p=settings.llm_top_p,
        top_k=settings.llm_top_k,
        num_predict=settings.llm_num_predict,
        repeat_penalty=settings.llm_repeat_penalty,
        seed=settings.llm_seed,
        keep_alive=settings.ollama_keep_alive,
    )


def get_prompt_template() -> PromptTemplate:
    """Provide the RAG prompt template."""
    return PromptTemplate()


@lru_cache
def get_metrics_collector() -> MetricsCollector:
    """Provide the process-wide metrics collector (singleton)."""
    return MetricsCollector()


def get_answer_generator(
    hybrid_search: HybridSearchService = Depends(get_hybrid_search_service),
    reranker: Reranker = Depends(get_reranker),
    context_builder: ContextBuilder = Depends(get_context_builder),
    ollama_client: OllamaClient = Depends(get_ollama_client),
    prompt_template: PromptTemplate = Depends(get_prompt_template),
    audit_service: AuditService = Depends(get_audit_service),
    metrics: MetricsCollector = Depends(get_metrics_collector),
) -> AnswerGenerator:
    """Provide the answer generation orchestrator."""
    return AnswerGenerator(
        hybrid_search=hybrid_search,
        reranker=reranker,
        context_builder=context_builder,
        ollama_client=ollama_client,
        prompt_template=prompt_template,
        audit_service=audit_service,
        metrics=metrics,
    )


def get_chat_generator(
    hybrid_search: HybridSearchService = Depends(get_hybrid_search_service),
    reranker: Reranker = Depends(get_reranker),
    context_builder: ContextBuilder = Depends(get_context_builder),
    text_client: OllamaClient = Depends(get_ollama_client),
    vision_client: OllamaClient = Depends(get_vision_ollama_client),
    prompt_template: PromptTemplate = Depends(get_prompt_template),
    audit_service: AuditService = Depends(get_audit_service),
    metrics: MetricsCollector = Depends(get_metrics_collector),
) -> ChatGenerator:
    """Provide the multimodal chat generation orchestrator.

    Text-only turns use the text model; image turns use the vision model.
    """
    return ChatGenerator(
        hybrid_search=hybrid_search,
        reranker=reranker,
        context_builder=context_builder,
        ollama_client=text_client,
        vision_ollama_client=vision_client,
        prompt_template=prompt_template,
        audit_service=audit_service,
        metrics=metrics,
    )


def get_current_principal(
    x_authenticated_user: str | None = Header(default=None),
    x_authenticated_sid: str | None = Header(default=None),
) -> Principal | None:
    """Resolve the authenticated principal from request headers."""
    headers: dict[str, str] = {}
    if x_authenticated_user:
        headers["X-Authenticated-User"] = x_authenticated_user
    if x_authenticated_sid:
        headers["X-Authenticated-Sid"] = x_authenticated_sid
    return extract_principal(headers)
