# Enterprise Knowledge Hub Plan (Canonical End-to-End)

> **RE-SCOPE (2026):** This plan originally described a governed, multi-user
> platform. The product was re-scoped to a **local-first, anonymous multimodal
> support chatbot** with a **separate offline ingestion** step. The original
> sections are retained for history, with the key decisions and rules updated
> below. Net changes: chat is anonymous (no login, no Windows auth, no
> query-time RBAC/classification gate); input is text plus an optional image
> (two Ollama models, `qwen2.5` for text and `qwen2.5vl` for vision); ingestion
> is run offline from `knowledge_sources.yaml` via `scripts.ingest`; the API
> surface is `health` + `chat` only; the frontend is a single Streamlit Chat
> page; the in-process scheduler is off by default. Classification labels are
> kept as ingestion-time metadata only.

## 1) Objective
Build a production-grade, local-first, **anonymous multimodal support chatbot**
(not a governed multi-user platform) using FastAPI, Python, Microsoft SQL
Server, Qdrant, Ollama (`qwen2.5` chat + `qwen2.5vl` vision), BGE-M3 embeddings,
and Streamlit. Knowledge is loaded by a separate **offline ingestion** step;
the chat app answers questions — with optional image input — grounded strictly
in the ingested content.

## 2) Scope and Operating Constraints
1. All processing is on-prem and local.
2. No OpenAI API or cloud LLM services.
3. No cloud embeddings and no cloud vector database.
4. No external data transmission.
5. All inference runs through local Ollama.

## 3) Locked Decisions (current, post re-scope)
1. Frontend: Streamlit, a single Chat page, no login.
2. Access: chat is **anonymous**; there is no Windows-integrated auth and no
   per-user access control at query time.
3. SQL Server: local instance and system of record.
4. Qdrant: local standalone service (non-Docker).
5. Versioning policy: latest operational version only.
6. Scale target: medium architecture for current usage.
7. Ollama runtime: same VM as FastAPI and Streamlit; two models pulled
   (`qwen2.5`, `qwen2.5vl`).
8. Ingestion: an **offline** step driven by `knowledge_sources.yaml` (folders +
   URLs) via `scripts.ingest`; the in-process scheduler is off by default.
9. Classification: retained as ingestion-time metadata only, not a query-time
   gate.

## 4) Knowledge Sources
### 4.1 File and Content Types
1. PDF
2. DOCX
3. PPTX
4. XLSX
5. CSV
6. HTML
7. Images (OCR)
8. Enterprise websites and knowledge portals
9. Nested folders and subfolders

### 4.2 Primary Sources
1. SharePoint root: General folder under enterprise SharePoint document library.
2. Website domains:
	1. https://docs.hexagonali.com/p/PASOTI
	2. https://docs.hexagonali.com/p/PASDashboard
	3. https://docs.hexagonali.com/p/PASICS
	4. https://docs.hexagonali.com/p/PASPSI

## 5) Non-Negotiable Architecture Rules (current, post re-scope)
1. Chat is anonymous; retrieval applies **no** per-user RBAC or classification
   gate (the hybrid search receives `None` filters).
2. SQL Server remains the source of truth; Qdrant is a retrieval projection.
3. Hybrid retrieval is mandatory: dense retrieval, BM25, fusion, optional
   reranking.
4. Chunking must be hierarchical and semantic; fixed-size-only chunking is
   forbidden.
5. Every answer must include source document, page number, section, and
   confidence.
6. Generation must only use retrieved enterprise context; image input is
   processed locally (`qwen2.5vl`).
7. Ingestion runs offline from `knowledge_sources.yaml` via `scripts.ingest`.
8. Fallback response when evidence is absent must be exact:
	I could not find this information in the enterprise knowledge base.

## 6) Historical Baseline Architecture (pre re-scope archive)

The remaining sections in this file preserve the original pre re-scope plan for
delivery history. They are archived context, not the current architecture
contract. For current behavior, use Sections 1, 3, and 5 in this file and the
active reference docs under `docs/`.

### 6.1 Logical Planes
1. Ingestion Plane
	1. Source discovery
	2. Parsing
	3. OCR
	4. Semantic chunking
	5. Embedding
	6. Index/update/delete propagation
2. Storage and Governance Plane
	1. SQL Server for users, roles, permissions, documents, jobs, and audits
	2. Qdrant for vectors and retrieval metadata
3. Retrieval Plane
	1. Metadata and permission pre-filtering
	2. Dense search (Qdrant) and BM25 (SQL full-text)
	3. Rank fusion and reranking
	4. Context assembly
4. Generation Plane
	1. Prompt construction from retrieved context
	2. Local Ollama Qwen answer generation
	3. Citation and confidence packaging

### 6.2 Core Patterns
1. SOLID service decomposition.
2. Dependency Injection for runtime composition.
3. Repository Pattern for persistence boundaries.
4. Service Layer Pattern for business orchestration.
5. Typed contracts with Pydantic models.
6. Structured logging, correlation IDs, and explicit error domains.

## 7) Canonical Repository Structure
```text
enterprise-knowledge-hub/
|- backend/
|  |- app/
|  |  |- main.py
|  |  |- config.py
|  |  |- dependencies.py
|  |  |- core/
|  |  |  |- security.py
|  |  |  |- logger.py
|  |  |  |- exceptions.py
|  |  |- domain/
|  |  |  |- user.py
|  |  |  |- role.py
|  |  |  |- document.py
|  |  |  |- chunk.py
|  |  |  |- audit_log.py
|  |  |- data/
|  |  |  |- sql/
|  |  |  |  |- connection.py
|  |  |  |  |- models.py
|  |  |  |  |- migrations/
|  |  |  |- vector/
|  |  |  |  |- qdrant_client.py
|  |  |  |  |- vector_store.py
|  |  |- repositories/
|  |  |  |- user_repository.py
|  |  |  |- role_repository.py
|  |  |  |- document_repository.py
|  |  |  |- chunk_repository.py
|  |  |  |- audit_repository.py
|  |  |- services/
|  |  |  |- ingestion/
|  |  |  |  |- file_monitor.py
|  |  |  |  |- web_crawler.py
|  |  |  |  |- document_parser.py
|  |  |  |  |- chunking.py
|  |  |  |  |- embedding.py
|  |  |  |  |- ingestion_orchestrator.py
|  |  |  |- retrieval/
|  |  |  |  |- hybrid_search.py
|  |  |  |  |- reranker.py
|  |  |  |  |- context_builder.py
|  |  |  |- generation/
|  |  |  |  |- ollama_client.py
|  |  |  |  |- prompt_template.py
|  |  |  |  |- answer_generator.py
|  |  |  |- security/
|  |  |  |  |- rbac_service.py
|  |  |  |  |- audit_service.py
|  |  |- api/
|  |  |  |- v1/
|  |  |  |  |- routes/
|  |  |  |  |  |- search.py
|  |  |  |  |  |- documents.py
|  |  |  |  |  |- sources.py
|  |  |  |  |  |- admin.py
|  |  |  |  |  |- audit.py
|  |  |  |  |- schemas.py
|  |  |- jobs/
|  |  |  |- scheduler.py
|  |  |  |- crawl_jobs.py
|  |  |  |- ingestion_jobs.py
|  |  |  |- reconciliation_jobs.py
|  |- tests/
|     |- unit/
|     |- integration/
|- frontend/
|  |- streamlit_app.py
|  |- pages/
|  |  |- 01_Search.py
|  |  |- 02_Documents.py
|  |  |- 03_Admin.py
|  |  |- 04_Audit.py
|  |- utils/
|     |- api_client.py
|- scripts/
|  |- setup_db.sql
|  |- init_qdrant.py
|  |- seed_roles.py
|- docs/
|  |- ARCHITECTURE.md
|  |- API.md
|  |- SECURITY.md
|  |- OPERATIONS.md
```

## 8) SQL Server Schema (System of Record)
Mandatory entities:
1. Users
2. Roles
3. UserRoles
4. Permissions
5. Documents
6. DocumentVersions
7. Chunks
8. ChunkACL
9. FolderSources
10. WebsiteSources
11. CrawlJobs
12. ProcessingJobs
13. AuditLog

Design notes:
1. Keep stable document_id and chunk_id keys.
2. Persist content_hash and source timestamps for change detection.
3. Persist classification (Public/Internal/Confidential/Restricted).
4. Maintain ACL projection at chunk level.

## 9) End-to-End Processing Flows
### 9.1 Folder Discovery and Reindex Flow
1. Watchdog monitors configured root recursively.
2. Detect new, modified, deleted files, and newly created subfolders.
3. Compute content hash and compare against SQL record.
4. Parse only changed/new files.
5. Chunk semantically with hierarchy metadata.
6. Generate embeddings via local BGE-M3.
7. Upsert SQL records and Qdrant vectors.
8. Remove vectors and mark deleted for removed files.
9. Write processing and audit logs.

### 9.2 Website Crawl and Reindex Flow
1. Start from approved root URLs.
2. Enforce same-domain and depth limits.
3. Build parent-child URL tree.
4. Extract content and metadata.
5. Detect changes via URL+content hash.
6. Parse/chunk/embed changed pages only.
7. Upsert SQL and Qdrant.
8. Persist crawl run metrics and audit records.

### 9.3 Query and Answer Flow
1. Identify user and resolve roles/permissions.
2. Build security and classification filter set.
3. Run metadata pre-filter.
4. Run dense retrieval (Qdrant) and BM25 retrieval (SQL) in parallel.
5. Fuse ranks with RRF.
6. Rerank top candidates.
7. Build context window with citations.
8. Generate answer with local Qwen via Ollama.
9. Return answer with source, page, section, confidence.
10. Persist full audit trail.

## 10) Chunking and Metadata Contract
Each chunk must include:
1. chunk_id
2. document_id
3. section_name
4. page_number (if applicable)
5. heading_path
6. hierarchy_level
7. parent_chunk_id (if child)
8. classification
9. acl_roles
10. source_type and source_locator
11. content_hash
12. embedding_model_version

## 11) Historical API Surface (pre re-scope)
1. POST /api/v1/search
2. GET /api/v1/documents
3. POST /api/v1/documents/upload
4. DELETE /api/v1/documents/{document_id}
5. GET /api/v1/sources/folders
6. POST /api/v1/sources/folders
7. GET /api/v1/sources/websites
8. POST /api/v1/sources/websites
9. POST /api/v1/sources/websites/{source_id}/crawl
10. GET /api/v1/jobs
11. GET /api/v1/audit

## 12) Historical Streamlit Experience (pre re-scope)
1. Search page
	1. Query box, filters, answer panel, citations panel.
2. Documents page
	1. Upload, status, source metadata, last indexed.
3. Admin page
	1. Manage folder and website sources, run jobs.
4. Audit page
	1. Access log, query log, job log.
5. Role-aware page and action visibility.

## 13) Historical Security and Compliance Controls (pre re-scope)
1. RBAC enforced before retrieval.
2. Classification filtering (Public/Internal/Confidential/Restricted).
3. Windows-integrated identity resolution.
4. Input validation and parameterized SQL queries.
5. Structured audit events for search, access, ingest, crawl, admin actions.
6. Secrets stored locally and not logged.

## 14) Historical Operations, Scheduling, and Reliability (pre re-scope)
1. Scheduler jobs
	1. File monitor processing loop (near-real-time).
	2. Daily website recrawl.
	3. Reconciliation job for SQL-Qdrant consistency.
	4. Cleanup and retention job.
2. Reliability controls
	1. Idempotent upserts.
	2. Retry with backoff for transient failures.
	3. Dead-letter handling for persistent failures.
3. Observability
	1. Correlation IDs.
	2. Structured logs.
	3. Metrics: ingestion throughput, retrieval latency (p50/p95), job success rate.

## 15) Delivery Roadmap and Exit Criteria

Delivery status as of 2026-06-24. All eight phases are complete. Test counts are cumulative.

### Phase 0 (Week 0-1): Engineering Readiness — COMPLETE
1. Copilot instruction files and workflow docs created.
2. Local dev settings and task/launch configs created.

Delivered:
- `.github/copilot-instructions.md`, `backend.instructions.md`, `frontend.instructions.md`, `sql.instructions.md`, `tests.instructions.md`
- `.vscode/extensions.json`, `settings.json`, `tasks.json`, `launch.json`
- `docs/DEVELOPMENT_WORKFLOW.md`, `docs/SECURE_CODING_CHECKLIST.md`

Exit criteria met:
1. All readiness artifacts exist and are reviewed.

### Phase 1 (Week 1-2): Platform Foundation — COMPLETE (7 tests)
1. FastAPI skeleton, DI, middleware, health endpoints.
2. SQL migrations and seed data for roles and permissions.
3. Qdrant collection initialization.
4. Repository and security service baseline.

Delivered:
- `backend/app/main.py`, `config.py`, `dependencies.py`
- `backend/app/core/security.py`, `logger.py`, `exceptions.py`
- `backend/app/data/sql/connection.py`, `models.py`, migrations
- `backend/app/data/vector/qdrant_client.py`, `vector_store.py`
- All repository files: user, role, document, chunk, audit
- `backend/app/services/security/rbac_service.py`, `audit_service.py`
- `scripts/setup_db.sql`, `scripts/init_qdrant.py`, `scripts/seed_roles.py`

Exit criteria met:
1. Health endpoints pass. SQL and Qdrant connectivity validated.
2. RBAC permission checks return expected results.

### Phase 2 (Week 3-4): Ingestion Pipeline — COMPLETE (24 tests)
1. Multi-format parsing and OCR.
2. Hierarchical semantic chunking.
3. File monitoring and incremental reindexing.
4. Embedding and dual-store upsert orchestration.

Delivered:
- `backend/app/services/ingestion/document_parser.py` (PDF, DOCX, PPTX, XLSX, CSV, HTML, Image/OCR)
- `backend/app/services/ingestion/chunking.py` (hierarchical semantic chunker, 3-level hierarchy)
- `backend/app/services/ingestion/embedding.py` (BGE-M3 via FlagEmbedding, batch, lazy-load)
- `backend/app/services/ingestion/file_monitor.py` (watchdog, debounce, supported extensions)
- `backend/app/services/ingestion/ingestion_orchestrator.py` (parse→chunk→embed→SQL+Qdrant→audit)
- `backend/app/api/v1/routes/documents.py`
- `backend/app/repositories/processing_job_repository.py`

Exit criteria met:
1. New, modified, deleted files handled correctly.
2. Chunk metadata includes hierarchy, section, page, ACL, classification.

### Phase 3 (Week 4-5): Website Crawling — COMPLETE (35 tests)
1. Recursive crawler with depth and domain controls.
2. Change detection and scheduled recrawl.

Delivered:
- `backend/app/services/ingestion/web_crawler.py` (Playwright, BFS, domain allow-list)
- `backend/app/services/ingestion/crawl_orchestrator.py`
- `backend/app/api/v1/routes/sources.py` (GET/POST/DELETE websites and folders)
- `backend/app/repositories/website_source_repository.py`, `crawl_job_repository.py`
- `backend/app/jobs/crawl_jobs.py`
- `backend/app/domain/website_source.py`
- `scripts/seed_websites.py`

Exit criteria met:
1. Approved docs site hierarchy ingested with parent-child URL tracking.
2. Only changed pages are reindexed.

### Phase 4 (Week 5-6): Retrieval and Generation — COMPLETE (50 tests)
1. Hybrid retrieval pipeline (metadata + dense + BM25 + RRF + rerank).
2. Grounded generation via Ollama Qwen.

Delivered:
- `backend/app/services/retrieval/hybrid_search.py` (RBAC pre-filter, RRF fusion)
- `backend/app/services/retrieval/reranker.py` (passthrough or cross-encoder)
- `backend/app/services/retrieval/context_builder.py` (numbered context, token budget)
- `backend/app/services/generation/ollama_client.py`
- `backend/app/services/generation/prompt_template.py` (exact fallback string enforced)
- `backend/app/services/generation/answer_generator.py`
- `backend/app/api/v1/routes/search.py`
- `backend/app/domain/search.py`

Exit criteria met:
1. Retrieval chain: metadata → dense/BM25 → fusion → rerank → context → generation.
2. Unauthorized chunks never appear. Answers include citation, source, page, confidence.
3. Missing evidence returns exact fallback string.

### Phase 5 (Week 6-7): API and Streamlit UX — COMPLETE (59 tests)
1. V1 APIs implemented and secured.
2. Streamlit pages implemented with role-aware controls.

Delivered:
- `backend/app/api/v1/routes/jobs.py`, `audit.py` (folder sources, jobs, audit APIs)
- `backend/app/repositories/folder_source_repository.py`
- `backend/app/domain/folder_source.py`, `job.py`
- Full Streamlit frontend: `frontend/streamlit_app.py`
- `frontend/pages/01_Search.py`, `02_Documents.py`, `03_Admin.py`, `04_Audit.py`
- `frontend/utils/api_client.py`
- Note: admin actions are part of `sources.py`; no separate `admin.py` route was needed.

Exit criteria met:
1. End users can query and receive grounded answers.
2. Admin users can manage sources and run jobs.

### Phase 6 (Week 7): Production Operations — COMPLETE (66 tests)
1. Schedulers, observability, and reconciliation live.

Delivered:
- `backend/app/jobs/scheduler.py` (APScheduler BackgroundScheduler, folder monitors, cron jobs)
- `backend/app/jobs/ingestion_jobs.py` (process_folder_event, drain_folder_events)
- `backend/app/jobs/reconciliation_jobs.py` (SQL–Qdrant orphan cleanup)
- `backend/app/jobs/_helpers.py` (shared ACL resolution)
- `backend/app/data/vector/vector_store.py` additions (list_all_ids, delete_points)
- `backend/app/repositories/chunk_repository.py` addition (list_all_ids)
- `backend/.env.example` scheduler settings
- `backend/requirements.txt` APScheduler==3.11.0

Exit criteria met:
1. File monitor drains events on schedule; website recrawl and reconciliation run as cron jobs.
2. Scheduler startup is non-fatal; failures are logged.

### Phase 7 (Week 8): Quality and Hardening — COMPLETE (130 tests)
1. Unit, integration, security, and performance tests complete.

Delivered:
- `backend/tests/security/test_authorization_boundaries.py` (15 security tests total)
- `backend/tests/security/test_classification_leakage.py`
- `backend/tests/unit/test_security_core.py`, `test_exceptions.py`, `test_reranker.py`
- `backend/tests/unit/test_prompt_template.py`, `test_audit_service.py`, `test_ollama_client.py`
- `backend/tests/unit/test_scheduler_startup_scan.py`
- `backend/tests/integration/test_health_api.py`, `test_audit_api.py`, `test_jobs_api.py`
- `backend/tests/integration/test_search_api.py`, `test_sources_websites_api.py`
- `backend/tests/performance/test_chunking_throughput.py`, `test_concurrent_requests.py`
- `AppScheduler._enqueue_existing_files` startup scan
- `pyproject.toml` performance marker registration

Exit criteria met:
1. 130/130 tests pass. Security boundary and classification leakage tests pass.
2. Performance baseline achieved: chunking <500ms, 20 concurrent requests median <200ms.

## 16) Test Strategy (Mandatory)
1. Unit tests
	1. Parsers for each supported format.
	2. Semantic chunker hierarchy and metadata preservation.
	3. RBAC and classification logic.
	4. Retrieval fusion and reranking logic.
2. Integration tests
	1. End-to-end folder ingestion.
	2. End-to-end website crawling.
	3. End-to-end secure retrieval and generation.
3. Security tests
	1. Authorization boundary tests.
	2. Leakage prevention tests.
4. Performance tests
	1. Concurrent user query tests.
	2. Ingestion throughput tests.

## 17) Risks and Mitigations
1. SQL-Qdrant drift
	1. Mitigation: reconciliation job and idempotent writes.
2. OCR quality variability
	1. Mitigation: confidence thresholds and parser quality flags.
3. VM resource contention (FastAPI + Streamlit + Ollama)
	1. Mitigation: worker tuning, queue limits, model warmup.
4. Retrieval latency under growth
	1. Mitigation: top-k tuning, reranker budget control, caching hot queries.

## 18) Change Management
1. This file is the single canonical plan.
2. Updates must modify this plan in place, not append duplicate sections.
3. Any scope, architecture, or governance change requires explicit revision here before implementation.

## 19) Sprint 8 — Hardening, Observability & Documentation (COMPLETE)

Sprint 8 delivered all 13 post-delivery backlog items (B-01–B-13) across seven
phases. Full suite: **163 tests passing** (130 baseline + 33 new). All work is
stub-based where infrastructure would otherwise be required; no test depends on
live SQL Server, Qdrant, or Ollama.

### Phase 8A — Retry & Resilience (COMPLETE)
- `app/core/retry.py` — `retry_with_backoff()` with exponential backoff + ±20% jitter.
- `OllamaClient.complete()` and `VectorStore.upsert()/search()` wrapped with retry.
- Config: `max_retry_attempts`, `retry_base_delay_seconds`. DI wired.
- Tests: `tests/unit/test_retry.py` (4).

### Phase 8B — Dead-Letter Handling (COMPLETE)
- `FailedEventModel` (`FailedEvents` table) + Alembic migration `0002_add_failed_events`.
- `domain/failed_event.py`, `repositories/failed_event_repository.py`.
- `drain_folder_events` and `run_crawl_for_source`/scheduler write failures to dead-letter.
- Tests: `tests/unit/test_dead_letter.py` (4).

### Phase 8C — Metrics (COMPLETE)
- `app/core/metrics.py` — thread-safe `MetricsCollector` (ingestion/search/crawl/retry counters).
- `IngestionOrchestrator` and `AnswerGenerator` instrumented; DI singleton via `get_metrics_collector`.
- Tests: `tests/unit/test_metrics.py` (3).

### Phase 8D — Cleanup / Retention (COMPLETE)
- `app/jobs/cleanup_jobs.py` — purge old processing jobs and resolved dead-letter events.
- `ProcessingJobRepository.delete_completed_before`, `FailedEventRepository.delete_resolved_before`.
- Config: `cleanup_hour`, `cleanup_retention_days`. Scheduler daily cron registered.
- Tests: `tests/unit/test_cleanup_jobs.py` (3).

### Phase 8E — Admin API (COMPLETE)
- `app/api/v1/routes/admin.py` — full user management (list/create/activate), role
  assignment (list/assign/revoke), dead-letter ops (list/resolve), metrics. Admin-role guard.
- `UserRepository.create/set_active`, `RoleRepository.get_by_id/assign_role/revoke_role`.
- Admin schemas added; DI + router registration in `main.py`.
- Tests: `tests/integration/test_admin_api.py` (11).

### Phase 8F — E2E + Load Tests (COMPLETE)
- `tests/e2e/test_e2e_pipeline.py` (5, `@pytest.mark.e2e`) — stub-based ingest→answer flow.
- `tests/load/test_load_concurrency.py` (3, `@pytest.mark.load`) — concurrency / thread-safety.
- `pyproject.toml` registers `e2e` and `load` markers.

### Phase 8G — Technical Documentation (COMPLETE)
- `docs/ARCHITECTURE.md`, `docs/API.md`, `docs/OPERATIONS.md`, `docs/SECURITY.md`,
  `docs/RELEASE_READINESS.md`.

### Backlog Item Disposition (B-01–B-13)
| Item | Description | Phase |
|------|-------------|-------|
| B-01 | `docs/ARCHITECTURE.md` | 8G |
| B-02 | `docs/API.md` | 8G |
| B-03 | `docs/OPERATIONS.md` | 8G |
| B-04 | `docs/SECURITY.md` | 8G |
| B-05 | `docs/RELEASE_READINESS.md` | 8G |
| B-06 | Retry with backoff | 8A |
| B-07 | Dead-letter handling | 8B |
| B-08 | Metrics pipeline | 8C |
| B-09 | Cleanup / retention job | 8D |
| B-10 | End-to-end tests (stub-based) | 8F |
| B-11 | Load tests (stub-based) | 8F |
| B-12 | Admin API (user/role mgmt + ops) | 8E |
| B-13 | Release readiness | 8G |

## 20) Sprint 9 — Chat Interface with Multimodal Support (DONE)

Transform the product from a single-turn search box into a **persistent chat interface**
that accepts both text and screenshots as input, maintains multi-turn conversation history
within a session, and generates structured, grounded answers using a local vision-language
model. The existing Search, Documents, Admin, and Audit pages remain untouched.

### Goal
Ship a chat-first technical support assistant that:
1. Accepts **text and images (screenshots)** as input in the same message.
2. Maintains **multi-turn conversation history** within a session (last 6 turns).
3. Retrieves grounded context from the existing Qdrant + SQL hybrid pipeline.
4. Generates **structured answers** (headings, numbered steps, code blocks) via a local
   vision-language model (`qwen2.5vl`).
5. Returns citations, confidence, and the mandated fallback when evidence is absent.
6. Passes all 163 existing tests and adds ≥9 new tests (target: 172+ total).

### Architecture — Chat Pipeline

```
User message (text + optional image)
  → POST /api/v1/chat
    → RBAC / user resolution (existing pattern)
    → Hybrid retrieval on user text (existing pipeline, unchanged)
    → Rerank + context build (existing pipeline, unchanged)
    → build_chat_prompt(message, history[-6:], context, has_image)
    → OllamaClient.complete_multimodal(prompt, [image_b64])  if image
      OllamaClient.complete(prompt)                          if text-only
    → ChatResponse (answer, citations, confidence, fallback_used)
```

Model used for the chat endpoint: `qwen2.5vl` (Qwen visual-language; handles both
text-only and image+text natively). Configured via new `OLLAMA_VISION_MODEL` setting.
The existing `qwen2.5` model and `POST /api/v1/search` endpoint are **not changed**.

### Phase 9A — Backend: Config + OllamaClient Multimodal

- `backend/app/config.py` — add `ollama_vision_model: str = "qwen2.5vl"` after `ollama_model`.
- `backend/.env.example` — add `OLLAMA_VISION_MODEL=qwen2.5vl`.
- `backend/app/services/generation/ollama_client.py` — add `complete_multimodal(prompt, images: list[str]) -> str`.
  Sends `{"model": ..., "prompt": ..., "images": [base64], "stream": false}` to
  `/api/generate`. Same retry wrapper as `complete()`.

### Phase 9B — Backend: Prompt Template + Schemas + Chat Route

- `backend/app/services/generation/prompt_template.py` — add `build_chat_prompt(
  message, history, context_window, has_image=False) -> str`.
  Format: system instruction → prior turns (role/content) → numbered context → screenshot
  note (if image) → current message.
- `backend/app/api/v1/schemas.py` — add:
  - `ChatMessage(role: str, content: str)` — one history turn.
  - `ChatRequest(message: str, history: list[ChatMessage], image_b64: str | None, top_k: int = 10)`.
  - `ChatResponse(answer: str, citations: list[CitationResponse], confidence: float, fallback_used: bool)`.
- `backend/app/dependencies.py` — add `get_vision_ollama_client()` returning
  `OllamaClient(model=settings.ollama_vision_model, ...)`.
- `backend/app/api/v1/routes/chat.py` — **new file**. `POST /api/v1/chat`. Calls:
  hybrid_search → reranker → context_builder → build_chat_prompt →
  vision_client.complete_multimodal() or complete() → returns `ChatResponse`.
  Requires authenticated user; logs audit event.
- `backend/app/main.py` — register chat router.

### Phase 9C — Frontend: API Client + Chat Page

- `frontend/utils/api_client.py` — add `chat(message, history, image_b64=None, top_k=10)`
  method calling `POST /api/v1/chat`.
- `frontend/pages/05_Chat.py` — **new file**. Full chat UI:
  - `st.chat_message("user")` / `st.chat_message("assistant")` bubble rendering.
  - `st.chat_input("Ask a question…")` for text.
  - `st.file_uploader(type=["png","jpg","jpeg","bmp","webp"])` for screenshots.
  - Images resized to max 1280px wide (Pillow) before base64 encoding to keep payloads manageable.
  - Session state: `st.session_state.chat_history = []`; "Clear chat" button resets it.
  - Sends last 6 turns as history per request.
  - Displays answer (markdown), confidence caption, expandable citations dataframe.

### Phase 9D — Tests

- `tests/unit/test_chat_prompt_template.py` (3): history turns in prompt, image flag adds
  screenshot note, empty history works.
- `tests/unit/test_ollama_client_multimodal.py` (2): `complete_multimodal` sends `images`
  field; raises `InfrastructureError` on HTTP failure.
- `tests/integration/test_chat_api.py` (4): text-only chat, chat with image, fallback when
  no candidates, 403 without auth.

### Files Changed / Created

| File | Change |
|------|--------|
| `backend/app/config.py` | Add `ollama_vision_model` field |
| `backend/.env.example` | Add `OLLAMA_VISION_MODEL=qwen2.5vl` |
| `backend/app/services/generation/ollama_client.py` | Add `complete_multimodal()` |
| `backend/app/services/generation/prompt_template.py` | Add `build_chat_prompt()` |
| `backend/app/api/v1/schemas.py` | Add `ChatMessage`, `ChatRequest`, `ChatResponse` |
| `backend/app/dependencies.py` | Add `get_vision_ollama_client()` |
| `backend/app/api/v1/routes/chat.py` | **New** — chat endpoint |
| `backend/app/main.py` | Register chat router |
| `frontend/utils/api_client.py` | Add `chat()` method |
| `frontend/pages/05_Chat.py` | **New** — chat UI |
| `tests/unit/test_chat_prompt_template.py` | **New** |
| `tests/unit/test_ollama_client_multimodal.py` | **New** |
| `tests/integration/test_chat_api.py` | **New** |

### Exit Criteria
1. All 163 existing tests continue to pass unchanged.
2. 9 new tests pass (target cumulative: 172+).
3. `POST /api/v1/chat` returns structured answer with citations for a text query.
4. Sending a base64-encoded image produces an answer that references the image content.
5. Multi-turn: follow-up question uses prior context from history.
6. No candidates → exact fallback string returned.
7. No auth → 401; non-admin → 403 blocked by user-existence check.
8. `GET /api/v1/health/detail` still returns healthy.
9. Existing Search, Documents, Admin, Audit pages unaffected.

---

## 21) Sprint 10 — LLM Generation Configurability (COMPLETE)

Make answer generation tunable without code changes: configurable system prompts
and sampling parameters via `.env`, plus an optional baked Ollama model. The
mandatory no-evidence fallback directive remains non-overridable, preserving the
grounding contract.

### Phase 10A — Backend: Config + Prompt Template + Ollama Options

- `backend/app/config.py` — add generation settings after `ollama_vision_model`:
  `llm_temperature` (0.1), `llm_top_p` (0.9), `llm_top_k` (40),
  `llm_num_predict` (2048), `llm_repeat_penalty` (1.1), `llm_seed` (-1),
  `llm_system_prompt_rag` (""), `llm_system_prompt_chat` ("").
- `backend/app/services/generation/prompt_template.py` — separate the
  non-overridable `_FALLBACK_DIRECTIVE`; accept `system_prompt_rag` /
  `system_prompt_chat` (empty = built-in default) and always append the fallback;
  expose `rag_system_prompt` / `chat_system_prompt` properties.
- `backend/app/services/generation/ollama_client.py` — build a generation
  `options` block (temperature, top_p, top_k, num_predict, repeat_penalty, seed)
  and include it in both `complete()` and `complete_multimodal()` payloads.
- `backend/app/dependencies.py` — wire the new settings into `get_ollama_client()`,
  `get_vision_ollama_client()`, and `get_prompt_template()`.
- `backend/.env.example` — add the `LLM_*` generation options.

### Phase 10B — Modelfile Generator

- `scripts/create_modelfile.py` — **new**. Reads settings, emits an Ollama
  `Modelfile` (`FROM` / `SYSTEM` / `PARAMETER`) and prints the
  `ollama create enterprise-assistant -f Modelfile` command (does not auto-run).

### Phase 10C — Tests

- Extend `tests/unit/test_prompt_template.py`, `test_chat_prompt_template.py`,
  `test_ollama_client.py`, `test_ollama_client_multimodal.py` to assert the
  configurable system prompts, the always-appended fallback directive, and the
  `options` block in request payloads.

### Phase 10D — Documentation

- Settings reference, admin how-to (§8.3 tuning, §8.4 baked model), deployment
  env review, end-user note, architecture (generation configuration + model
  adaptation roadmap), and operations runbook updated across `HELP_GUIDE.md`,
  `ADMIN_GUIDE.md`, `DEPLOYMENT_GUIDE.md`, `USER_GUIDE.md`, `README.md`,
  `docs/ARCHITECTURE.md`, `docs/OPERATIONS.md`, `docs/DEVELOPMENT_WORKFLOW.md`,
  and `docs/SPRINT_BOARD.md`.

### Files Changed / Created

| File | Change |
|------|--------|
| `backend/app/config.py` | Add 8 `llm_*` generation settings |
| `backend/app/services/generation/prompt_template.py` | Configurable system prompts + non-overridable fallback |
| `backend/app/services/generation/ollama_client.py` | Generation `options` block on both completions |
| `backend/app/dependencies.py` | Wire settings into clients + prompt template |
| `backend/.env.example` | Add `LLM_*` options |
| `scripts/create_modelfile.py` | **New** — Modelfile generator |
| `tests/unit/test_prompt_template.py` | Extend |
| `tests/unit/test_chat_prompt_template.py` | Extend |
| `tests/unit/test_ollama_client.py` | Extend |
| `tests/unit/test_ollama_client_multimodal.py` | Extend |

### Exit Criteria
1. All existing tests continue to pass.
2. New/extended assertions pass (configurable prompts, fallback always appended, options block sent).
3. `LLM_*` settings change generation behaviour on backend restart with no re-ingest.
4. `scripts.create_modelfile` produces a valid Ollama `Modelfile`.
5. No-evidence fallback string remains enforced regardless of custom prompts.
6. Documentation updated across all guideline and `docs/` references.

## 22) Sprint 11 — Ollama Latency & Reliability (COMPLETE)

Address the two felt pain points with local generation: perceived slowness and a
confusing error when an invalid image is attached. The work keeps models
resident, fails fast on client errors, and adds a benchmark to measure real
latency — all local-first, no infrastructure changes.

### Changes
- `backend/app/config.py` — new `ollama_keep_alive` setting (default `30m`).
- `backend/app/services/generation/ollama_client.py` — refactored to a shared
  `_generate()`; sends `keep_alive` on every request and builds the `options`
  block once. Failure classification: Ollama **4xx** (e.g. a rejected/invalid
  image) → `ValidationError` (HTTP 400, **not** retried); connection errors,
  timeouts, and **5xx** → `InfrastructureError` (HTTP 503, retried with backoff).
- `backend/app/dependencies.py` — `keep_alive` wired into the chat and vision
  clients.
- `backend/.env.example` — `OLLAMA_KEEP_ALIVE`.
- `scripts/benchmark_ollama.py` — **new**. Measures cold model-load vs
  steady-state p50/p95 for the chat model and (with `--vision`) the image path.

### Files
| File | Type |
|------|------|
| `backend/app/config.py` | `ollama_keep_alive` setting |
| `backend/app/services/generation/ollama_client.py` | Shared `_generate()`, keep_alive, 4xx/5xx classification |
| `backend/app/dependencies.py` | Wire keep_alive into both clients |
| `backend/.env.example` | `OLLAMA_KEEP_ALIVE` |
| `scripts/benchmark_ollama.py` | **New** — latency benchmark |
| `tests/unit/test_ollama_client.py` | Extend (keep_alive, no-retry-4xx, retry-5xx) |

### Exit Criteria
1. All existing tests continue to pass.
2. `keep_alive` is sent on every Ollama request and configurable via `.env`.
3. A rejected image fails in a single attempt with an actionable HTTP 400; transient 5xx/timeouts still retry.
4. `scripts.benchmark_ollama` runs and separates warm-up from steady-state latency.
5. Documentation updated across all guideline and `docs/` references.

