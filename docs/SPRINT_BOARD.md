# Enterprise Knowledge Hub Sprint Board

> **RE-SCOPE (2026):** The product was re-scoped from a governed, multi-user
> platform to a **local-first, anonymous multimodal support chatbot** with a
> **separate offline ingestion** step. The Sprint 0–7 history below is preserved
> as delivered. The re-scope changes (anonymous chat, text+image input, two
> Ollama models `qwen2.5`/`qwen2.5vl`, YAML-driven `scripts.ingest`, scheduler
> off by default, removal of the login/RBAC/admin API surface) are summarized in
> the **Re-Scope Delivery** section at the bottom of this board. Where the
> original guardrails below mention RBAC-before-retrieval and per-user auditing,
> those no longer apply on the chat path — see the updated guardrails.

## Board Configuration
- Project: Enterprise Knowledge Hub (Local-First)
- Architecture: FastAPI + SQL Server + Qdrant + Ollama (`qwen2.5` + `qwen2.5vl`) + BGE-M3 + Streamlit
- Cadence: 1-week sprints
- Timeline: Sprint 0 to Sprint 7 (8 weeks) — ALL COMPLETE as of 2026-06-24
- Team model: Platform + Data Ingestion + Retrieval/AI + Frontend + QA/SecOps
- Status workflow: Backlog → In Progress → In Review → Done

## Definition of Done (Global)
1. Code is typed, linted, and unit-tested.
2. Security controls are enforced and tested for new capability.
3. Structured logs and error handling are implemented.
4. API contracts are versioned and documented.
5. Operational events are logged for relevant actions.
6. Acceptance criteria for sprint stories are passed.

## Non-Negotiable Guardrails (current, post re-scope)
1. Local-first only; no cloud AI/vector services; no external transmission of content.
2. Chat is **anonymous** — no login, no per-user RBAC or classification gate at query time.
3. Multimodal input: text plus optional image, processed locally (`qwen2.5` / `qwen2.5vl`).
4. Ingestion is an **offline** step driven by `knowledge_sources.yaml` via `scripts.ingest`.
5. SQL Server is source of truth; Qdrant is retrieval projection.
6. Hybrid retrieval includes dense retrieval, BM25, fusion, and optional reranking.
7. Responses include source document, page, section, confidence.
8. Fallback answer must be exactly:
   I could not find this information in the enterprise knowledge base.

---

## Sprint 0: Engineering Readiness — DONE
### Goal
Establish delivery governance, developer workflow, and baseline project tooling.

### Stories — Done
- S0-1: Create Copilot governance and instruction files. ✓
- S0-2: Configure VS Code workspace settings, tasks, and launch profiles. ✓
- S0-3: Define development workflow and secure coding checklist. ✓
- S0-4: Establish branching, PR template, and quality gates policy. ✓

### Delivered
- `.github/copilot-instructions.md`
- `.github/instructions/backend.instructions.md`
- `.github/instructions/frontend.instructions.md`
- `.github/instructions/sql.instructions.md`
- `.github/instructions/tests.instructions.md`
- `.vscode/extensions.json`, `settings.json`, `tasks.json`, `launch.json`
- `docs/DEVELOPMENT_WORKFLOW.md`
- `docs/SECURE_CODING_CHECKLIST.md`

---

## Sprint 1: Platform Foundation — DONE (7 tests)
### Goal
Stand up the core backend runtime, persistence foundations, and security skeleton.

### Stories — Done
- S1-1: FastAPI app skeleton with middleware, exception handling, and health endpoints. ✓
- S1-2: SQL Server schema and migration framework with seed roles/permissions. ✓
- S1-3: Qdrant local collection initialization for BGE-M3 vectors. ✓
- S1-4: RBAC service baseline and repository abstractions. ✓

### Delivered
- `backend/app/main.py` (lifespan, middleware, exception handler, CORS)
- `backend/app/config.py` (Pydantic Settings, all environment fields)
- `backend/app/dependencies.py` (DI providers)
- `backend/app/core/security.py` (Principal, extract_principal, PRINCIPAL_HEADER)
- `backend/app/core/logger.py` (structlog, correlation ID middleware)
- `backend/app/core/exceptions.py` (AppError hierarchy: Validation/NotFound/Security/Repository/Infrastructure)
- `backend/app/data/sql/connection.py` (init_engine, session_scope, check_connectivity)
- `backend/app/data/sql/models.py` (all 13 SQLAlchemy models)
- `backend/app/data/sql/migrations/` (Alembic setup)
- `backend/app/data/vector/qdrant_client.py`
- `backend/app/data/vector/vector_store.py`
- `backend/app/repositories/` (user, role, document, chunk, audit)
- `backend/app/services/security/rbac_service.py`
- `backend/app/services/security/audit_service.py`
- `backend/app/api/v1/routes/health.py` (GET /health, GET /api/v1/health/detail)
- `scripts/setup_db.sql`, `scripts/init_qdrant.py`, `scripts/seed_roles.py`

### Exit Criteria Met
1. Health endpoints pass. SQL and Qdrant connectivity validated.
2. RBAC permission checks return expected results. 7/7 tests pass.

---

## Sprint 2: Ingestion Pipeline — DONE (24 tests)
### Goal
Implement structured document ingestion with semantic chunking and embedding projection.

### Stories — Done
- S2-1: Parser framework for PDF, DOCX, PPTX, XLSX, CSV, HTML, Images (OCR). ✓
- S2-2: Hierarchical semantic chunking preserving section/page metadata. ✓
- S2-3: Recursive folder monitoring and incremental reindexing. ✓
- S2-4: Local BGE-M3 embedding pipeline with batching. ✓
- S2-5: Ingestion orchestrator (parse → chunk → embed → SQL/Qdrant → audit). ✓

### Delivered
- `backend/app/services/ingestion/document_parser.py` (ParsedDocument, ParsedPage, ParsedSection; PdfParser, DocxParser, PptxParser, XlsxParser, CsvParser, HtmlParser, ImageParser, ParserDispatcher)
- `backend/app/services/ingestion/chunking.py` (SemanticChunker, 3-level hierarchy)
- `backend/app/services/ingestion/embedding.py` (EmbeddingService, BGE-M3, FlagEmbedding, lazy-load)
- `backend/app/services/ingestion/file_monitor.py` (FileMonitor, watchdog, debounce, SUPPORTED_EXTENSIONS)
- `backend/app/services/ingestion/ingestion_orchestrator.py`
- `backend/app/api/v1/routes/documents.py` (GET /api/v1/documents, POST /upload, DELETE /{id})
- `backend/app/repositories/processing_job_repository.py`
- `backend/app/domain/job.py`

### Exit Criteria Met
1. New, modified, deleted files detected and processed correctly.
2. Chunk metadata includes hierarchy, section, page, ACL, classification. 24/24 tests pass.

---

## Sprint 3: Enterprise Crawling — DONE (35 tests)
### Goal
Enable controlled recursive crawling for approved enterprise documentation sites.

### Stories — Done
- S3-1: Playwright crawler with recursive traversal and depth controls. ✓
- S3-2: Domain allow-list enforcement and parent-child URL graph tracking. ✓
- S3-3: Content-hash change detection and incremental recrawl. ✓
- S3-4: Crawl source management and scheduling endpoints. ✓

### Delivered
- `backend/app/services/ingestion/web_crawler.py` (WebCrawler, BFS, Playwright injectable, FetchedPage, CrawlResult)
- `backend/app/services/ingestion/crawl_orchestrator.py`
- `backend/app/api/v1/routes/sources.py` (GET/POST/DELETE websites; GET/POST/DELETE folders; POST crawl trigger)
- `backend/app/repositories/website_source_repository.py`
- `backend/app/repositories/crawl_job_repository.py`
- `backend/app/domain/website_source.py` (WebsiteSource, CrawlJob)
- `backend/app/domain/folder_source.py`
- `backend/app/jobs/crawl_jobs.py`
- `scripts/seed_websites.py`

### Exit Criteria Met
1. Approved root URLs crawled within depth limits; parent-child hierarchy persisted.
2. Only changed pages reindexed. 35/35 tests pass.

---

## Sprint 4: Hybrid Retrieval and Grounded Generation — DONE (50 tests)
### Goal
Deliver secure hybrid retrieval and context-grounded response generation.

### Stories — Done
- S4-1: Pre-retrieval metadata + RBAC + classification filtering. ✓
- S4-2: Parallel dense retrieval (Qdrant) + BM25 retrieval (SQL full-text). ✓
- S4-3: Reciprocal Rank Fusion and reranking service. ✓
- S4-4: Context builder with citation fields. ✓
- S4-5: Ollama Qwen response generation constrained to retrieved context. ✓

### Delivered
- `backend/app/domain/search.py` (SearchCandidate)
- `backend/app/services/retrieval/hybrid_search.py` (HybridSearchService, RRF fusion)
- `backend/app/services/retrieval/reranker.py` (passthrough or cross-encoder, lazy-load)
- `backend/app/services/retrieval/context_builder.py` (Citation, ContextWindow, ContextBuilder)
- `backend/app/services/generation/ollama_client.py`
- `backend/app/services/generation/prompt_template.py` (FALLBACK_RESPONSE constant)
- `backend/app/services/generation/answer_generator.py` (AnswerResult, AnswerGenerator)
- `backend/app/api/v1/routes/search.py` (POST /api/v1/search)

### Exit Criteria Met
1. Retrieval chain: RBAC pre-filter → dense/BM25 → RRF fusion → rerank → context → generation.
2. Unauthorized chunks never appear. Exact fallback string enforced. 50/50 tests pass.

---

## Sprint 5: API + Streamlit UX — DONE (59 tests)
### Goal
Ship a usable internal interface and operational API surface.

### Stories — Done
- S5-1: Finalize V1 APIs for search, documents, sources, jobs, audit. ✓
- S5-2: Build Streamlit Search page with filters and citation panel. ✓
- S5-3: Build Streamlit Documents page for upload and indexing status. ✓
- S5-4: Build Streamlit Admin page for source and job controls. ✓
- S5-5: Build Streamlit Audit page for traceability. ✓

### Delivered
- `backend/app/api/v1/routes/jobs.py` (GET /api/v1/jobs)
- `backend/app/api/v1/routes/audit.py` (GET /api/v1/audit)
- `backend/app/repositories/folder_source_repository.py`
- `frontend/streamlit_app.py` (session state, API base URL, username injection)
- `frontend/utils/api_client.py` (EnterpriseKnowledgeClient, all 14 API methods)
- `frontend/pages/01_Search.py`, `02_Documents.py`, `03_Admin.py`, `04_Audit.py`
- Note: Admin functionality (source/job management) is implemented in `sources.py`. No separate
  `admin.py` route file is needed; the sprint board entry was resolved by consolidation.

### Exit Criteria Met
1. End users can query and receive grounded answers via UI.
2. Admin users can manage sources and run jobs. 59/59 tests pass.

---

## Sprint 6: Operations, Reliability, and Governance — DONE (66 tests)
### Goal
Operationalize jobs, observability, and consistency controls.

### Stories — Done
- S6-1: Scheduler orchestration for file sync, recrawl, and reconciliation. ✓
- S6-2: Correlation IDs and structured logs throughout the stack. ✓
- S6-3: Processing job status tracking and failure handling. ✓
- S6-4: SQL–Qdrant consistency reconciliation tooling. ✓

### Delivered
- `backend/app/jobs/scheduler.py` (AppScheduler: BackgroundScheduler, folder monitors, drain/recrawl/reconcile crons, startup scan)
- `backend/app/jobs/ingestion_jobs.py` (process_folder_event, drain_folder_events)
- `backend/app/jobs/reconciliation_jobs.py` (reconcile_sql_qdrant: orphan vector cleanup)
- `backend/app/jobs/_helpers.py` (acl_for_classification shared helper)
- `backend/app/data/vector/vector_store.py` additions (list_all_ids, delete_points)
- `backend/app/repositories/chunk_repository.py` addition (list_all_ids)
- `backend/app/config.py` scheduler fields (scheduler_enabled, debounce, poll, recrawl/reconcile hours)
- `backend/requirements.txt` APScheduler==3.11.0
- `backend/.env.example` scheduler settings
- Note: `docs/OPERATIONS.md` was listed as a deliverable but was not written. Moved to Post-Sprint Backlog.

### Exit Criteria Met
1. File monitor drains events on interval; website recrawl and reconciliation run as daily cron jobs.
2. Scheduler startup is best-effort and non-fatal. 66/66 tests pass.

---

## Sprint 7: Quality Gates and Production Hardening — DONE (130 tests)
### Goal
Validate quality, security, and performance for controlled production rollout.

### Stories — Done
- S7-1: Unit tests for parsers, chunking, retrieval, RBAC, generation. ✓
- S7-2: Integration tests for end-to-end ingestion, crawling, and retrieval. ✓
- S7-3: Security tests for access boundary and leakage prevention. ✓
- S7-4: Performance baseline tests for medium-scale profile. ✓
- S7-5: Release readiness checklist and rollback runbook. ✗ (moved to Post-Sprint Backlog)

### Delivered
- `backend/tests/security/__init__.py`
- `backend/tests/security/test_authorization_boundaries.py` (12 tests: /health public; 11 routes → 403 without auth)
- `backend/tests/security/test_classification_leakage.py` (3 tests: viewer ceiling, admin ceiling, RBAC pre-filter in search)
- `backend/tests/unit/test_security_core.py` (3: extract_principal)
- `backend/tests/unit/test_exceptions.py` (7: AppError hierarchy + HTTP mapping via create_app)
- `backend/tests/unit/test_reranker.py` (3: passthrough, empty, model rescore)
- `backend/tests/unit/test_prompt_template.py` (3: FALLBACK_RESPONSE exact, query/context in prompt)
- `backend/tests/unit/test_audit_service.py` (5: each log_* maps to correct AuditAction)
- `backend/tests/unit/test_ollama_client.py` (4: complete, health_check, InfrastructureError on httpx failure)
- `backend/tests/unit/test_scheduler_startup_scan.py` (3: startup file scan via _enqueue_existing_files)
- `backend/tests/integration/test_health_api.py` (2: liveness, readiness)
- `backend/tests/integration/test_audit_api.py` (4: list, filter, unknown action 400, no auth 403)
- `backend/tests/integration/test_jobs_api.py` (3: list, limit, no auth 403)
- `backend/tests/integration/test_search_api.py` (4: happy path, no auth, empty query 422, unknown user 403)
- `backend/tests/integration/test_sources_websites_api.py` (7: full CRUD, https-only, dup 400)
- `backend/tests/performance/__init__.py`
- `backend/tests/performance/test_chunking_throughput.py` (1: 10 sections <500ms)
- `backend/tests/performance/test_concurrent_requests.py` (1: 20 concurrent requests median <200ms)
- `AppScheduler._enqueue_existing_files` startup folder scan implementation
- `backend/pyproject.toml` performance marker registration

### Exit Criteria Met
1. 130/130 tests pass. Security boundary and classification leakage tests pass.
2. Performance baseline: chunking <500ms, 20 concurrent list requests median <200ms.
3. Note: `tests/e2e_test.py`, `tests/load_test.py`, `docs/SECURITY.md`, `docs/RELEASE_READINESS.md` not delivered. Moved to Post-Sprint Backlog.

---

## Sprint 8 — Hardening, Observability & Documentation (DONE)

All 13 post-delivery backlog items (B-01–B-13) delivered across phases 8A–8G.
Full suite: 163 tests passing (130 baseline + 33 new). All tests stub-based;
none require live SQL Server, Qdrant, or Ollama.

### Documentation (Phase 8G)
- B-01: `docs/ARCHITECTURE.md` — narrative architecture overview ✓
- B-02: `docs/API.md` — V1 API reference with request/response examples ✓
- B-03: `docs/OPERATIONS.md` — scheduler runbook, recrawl, reconciliation, cleanup, dead-letter ✓
- B-04: `docs/SECURITY.md` — security posture, RBAC, classification, OWASP mapping ✓
- B-05/B-13: `docs/RELEASE_READINESS.md` — production release checklist ✓

### Reliability and Observability
- B-06 (Phase 8A): Retry with exponential backoff + jitter (`app/core/retry.py`); Ollama + Qdrant wrapped ✓
- B-07 (Phase 8B): Dead-letter handling (`FailedEvents`, repo, job wiring, admin ops) ✓
- B-08 (Phase 8C): `MetricsCollector` (ingestion/search/crawl/retry) exposed via admin metrics ✓
- B-09 (Phase 8D): Cleanup/retention job (`cleanup_jobs.py`) + daily scheduler cron ✓

### Advanced Testing (Phase 8F)
- B-10: `tests/e2e/test_e2e_pipeline.py` — stub-based end-to-end flow (`-m e2e`) ✓
- B-11: `tests/load/test_load_concurrency.py` — stub-based concurrency tests (`-m load`) ✓

### Admin API (Phase 8E)
- B-12: `backend/app/api/v1/routes/admin.py` — user management, role assignment, dead-letter ops, metrics ✓

---

## Sprint 9: Chat Interface with Multimodal Support — DONE
### Goal
Ship a chat-first technical support assistant: persistent multi-turn conversation, text +
screenshot input, local vision-language model (`qwen2.5vl`), grounded answers from the
existing Qdrant + SQL hybrid pipeline. Existing pages and endpoints untouched.

### Stories
- S9-1: Add `complete_multimodal()` to `OllamaClient`; add `OLLAMA_VISION_MODEL` config. (Phase 9A)
- S9-2: Add `build_chat_prompt()` to `PromptTemplate`; add `ChatMessage/ChatRequest/ChatResponse` schemas. (Phase 9B)
- S9-3: Implement `POST /api/v1/chat` route with RBAC, retrieval, history, and multimodal generation. (Phase 9B)
- S9-4: Add `get_vision_ollama_client()` DI provider; register chat router in `main.py`. (Phase 9B)
- S9-5: Add `chat()` method to `EnterpriseKnowledgeClient`; build `05_Chat.py` Streamlit page. (Phase 9C)
- S9-6: Unit and integration tests for multimodal client, chat prompt, and chat API. (Phase 9D)

### Planned Deliverables
- `backend/app/config.py` — `ollama_vision_model` field
- `backend/.env.example` — `OLLAMA_VISION_MODEL=qwen2.5vl`
- `backend/app/services/generation/ollama_client.py` — `complete_multimodal()` method
- `backend/app/services/generation/prompt_template.py` — `build_chat_prompt()` method
- `backend/app/api/v1/schemas.py` — `ChatMessage`, `ChatRequest`, `ChatResponse`
- `backend/app/dependencies.py` — `get_vision_ollama_client()` provider
- `backend/app/api/v1/routes/chat.py` (new)
- `backend/app/main.py` — chat router registration
- `frontend/utils/api_client.py` — `chat()` method
- `frontend/pages/05_Chat.py` (new)
- `tests/unit/test_chat_prompt_template.py` (3 tests)
- `tests/unit/test_ollama_client_multimodal.py` (2 tests)
- `tests/integration/test_chat_api.py` (4 tests)

### Exit Criteria
1. All 163 existing tests continue to pass. ✅
2. 9 new tests pass; cumulative total = 172. ✅
3. Chat endpoint returns grounded answer + citations for a text query. ✅
4. Image input produces an answer that reflects the screenshot content. ✅ (vision model `qwen2.5vl`)
5. Multi-turn: follow-up question uses prior conversation context. ✅ (last 6 turns)
6. No candidates → exact fallback message returned. ✅
7. No auth → 403; unknown user → 403. ✅
8. Existing Search, Documents, Admin, Audit pages unaffected. ✅

> Note: a small `ChatGenerator` service was added (`backend/app/services/generation/chat_generator.py`)
> to keep the chat route thin, mirroring `AnswerGenerator`. Run `ollama pull qwen2.5vl` before using image input.

---

## Sprint 10: LLM Generation Configurability — DONE
### Goal
Make answer generation tunable without code changes: env-driven system prompts and
sampling parameters, plus an optional baked Ollama model. The mandatory no-evidence
fallback directive stays non-overridable, preserving the grounding contract.

### Stories
- S10-1: Add `llm_*` generation settings (temperature, top_p, top_k, num_predict, repeat_penalty, seed, system prompts) to config. (Phase 10A)
- S10-2: Make `PromptTemplate` accept configurable system prompts and always append the non-overridable fallback directive. (Phase 10A)
- S10-3: Build a generation `options` block in `OllamaClient` for both `complete()` and `complete_multimodal()`. (Phase 10A)
- S10-4: Wire settings through `dependencies.py`; add `LLM_*` to `.env.example`. (Phase 10A)
- S10-5: Add `scripts.create_modelfile` to bake the system prompt + parameters into an Ollama `Modelfile`. (Phase 10B)
- S10-6: Extend unit tests for configurable prompts, fallback enforcement, and the options payload. (Phase 10C)
- S10-7: Document the feature across all guideline and `docs/` references. (Phase 10D)

### Delivered
- `backend/app/config.py` — 8 `llm_*` settings
- `backend/app/services/generation/prompt_template.py` — configurable prompts + non-overridable fallback
- `backend/app/services/generation/ollama_client.py` — generation `options` block
- `backend/app/dependencies.py` — settings wired into clients + prompt template
- `backend/.env.example` — `LLM_*` options
- `scripts/create_modelfile.py` (new)
- Extended unit tests: `test_prompt_template.py`, `test_chat_prompt_template.py`, `test_ollama_client.py`, `test_ollama_client_multimodal.py`
- Docs: `HELP_GUIDE.md`, `ADMIN_GUIDE.md` (§8.3/§8.4), `DEPLOYMENT_GUIDE.md`, `USER_GUIDE.md`, `README.md`, `docs/ARCHITECTURE.md`, `docs/OPERATIONS.md`, `docs/DEVELOPMENT_WORKFLOW.md`

### Exit Criteria
1. All existing tests continue to pass. ✅
2. New/extended assertions pass (configurable prompts, fallback always appended, options sent). ✅
3. `LLM_*` settings change generation behaviour on backend restart with no re-ingest. ✅
4. `scripts.create_modelfile` produces a valid Ollama `Modelfile`. ✅
5. No-evidence fallback string remains enforced regardless of custom prompts. ✅
6. Documentation updated across all guideline and `docs/` references. ✅

---

## Sprint 11: Ollama Latency & Reliability — DONE
### Goal
Remove the two felt pain points with local generation: perceived slowness (model
reloads on every call) and a confusing error when an invalid image is attached.
Keep models resident, fail fast on client errors, and give operators a way to
measure real latency.

### Stories
- S11-1: Add `ollama_keep_alive` setting (default `30m`) and send it as the request `keep_alive` field in `complete()` and `complete_multimodal()`. (Phase 11A)
- S11-2: Refactor `OllamaClient` to a shared `_generate()` and classify failures — Ollama **4xx** → `ValidationError` (HTTP 400, **not** retried); connection/timeout/**5xx** → `InfrastructureError` (HTTP 503, retried). (Phase 11A)
- S11-3: Wire `ollama_keep_alive` through `dependencies.py` (both clients); add `OLLAMA_KEEP_ALIVE` to `.env.example`. (Phase 11A)
- S11-4: Add `scripts.benchmark_ollama` to measure cold model-load vs steady-state p50/p95 (text and `--vision`). (Phase 11B)
- S11-5: Add unit tests for keep_alive payload, no-retry-on-4xx, and retry-on-5xx. (Phase 11C)
- S11-6: Document latency tuning + fast-fail behaviour across all guideline and `docs/` references. (Phase 11D)

### Delivered
- `backend/app/config.py` — `ollama_keep_alive`
- `backend/app/services/generation/ollama_client.py` — shared `_generate()`, 4xx/5xx classification, `keep_alive` payload
- `backend/app/dependencies.py` — `keep_alive` wired into both clients
- `backend/.env.example` — `OLLAMA_KEEP_ALIVE`
- `scripts/benchmark_ollama.py` (new)
- Extended unit tests: `test_ollama_client.py` (`test_complete_sends_keep_alive`, `test_complete_does_not_retry_on_4xx`, `test_complete_retries_on_5xx`)
- Docs: `HELP_GUIDE.md`, `ADMIN_GUIDE.md` (§8.5 + scenarios/troubleshooting), `DEPLOYMENT_GUIDE.md`, `USER_GUIDE.md`, `README.md`, `docs/ARCHITECTURE.md`, `docs/OPERATIONS.md`, `docs/DEVELOPMENT_WORKFLOW.md`

### Exit Criteria
1. All existing tests continue to pass. ✅
2. `keep_alive` is sent on every Ollama request and configurable via `.env`. ✅
3. A rejected image fails in a single attempt with an actionable HTTP 400; transient 5xx/timeouts still retry. ✅
4. `scripts.benchmark_ollama` runs and separates warm-up from steady-state. ✅
5. Documentation updated across all guideline and `docs/` references. ✅

---

## Operational Completion (Post-Sprint 9) — DONE
### Goal
Close the remaining operational gaps so the product is deployable end to end with
nothing outstanding.

### Items
- OC-1: Baseline Alembic migration `0001_initial_schema` (the missing parent of
  `0002_add_failed_events`). Creates all 13 tables in FK-dependency order with
  MSSQL `SYSUTCDATETIME()` server defaults, indexes, and unique constraints.
  Validated: `alembic history` shows `base → 0001 → 0002 (head)` and
  `alembic upgrade head --sql` renders valid MSSQL DDL. ✅
- OC-2: Fixed `migrations/env.py` configparser crash on the ODBC URL (`%`
  interpolation) by using `create_engine` with a module-level URL instead of
  `set_main_option`. This unblocked all Alembic runs. ✅
- OC-3: First-admin bootstrap script `scripts/seed_admin.py` (idempotent) to
  resolve the admin chicken-and-egg problem. Run `seed_roles` first. ✅
- OC-4: Lint baseline — `ruff check .` is clean across the codebase (B008
  FastAPI-`Depends` false positives suppressed via bugbear config; intentional
  S104/S311/F401/B017 annotated; mechanical UP/I auto-fixes applied). ✅
- OC-5: CI automation — `.github/workflows/ci.yml` runs ruff + pytest on
  ubuntu-latest (Python 3.11) using `backend/requirements-ci.txt` (full stack
  minus heavy lazily-imported deps). Timing-sensitive `performance`/`load`
  markers are excluded from the gate for determinism. ✅
- OC-6: Live-stack smoke test `scripts/smoke_test.py` — one command to verify
  SQL Server, Qdrant, Ollama text + vision models, and BGE-M3 embeddings on a
  running deployment. ✅

### Live verification (operator-run, requires infra)
The mocked test suite cannot exercise GPU models or running services. After
starting SQL Server, Qdrant, and Ollama and running `ollama pull qwen2.5` +
`ollama pull qwen2.5vl`, verify the full runtime with:
```
$env:PYTHONPATH="backend"
.\backend\.venv\Scripts\python.exe -m scripts.smoke_test
```

---

## Board Summary

### Done (all stories)
S0-1, S0-2, S0-3, S0-4,
S1-1, S1-2, S1-3, S1-4,
S2-1, S2-2, S2-3, S2-4, S2-5,
S3-1, S3-2, S3-3, S3-4,
S4-1, S4-2, S4-3, S4-4, S4-5,
S5-1, S5-2, S5-3, S5-4, S5-5,
S6-1, S6-2, S6-3, S6-4,
S7-1, S7-2, S7-3, S7-4,
Sprint 8: B-01 through B-13,
Sprint 9: S9-1 through S9-6,
Sprint 10: S10-1 through S10-7,
Sprint 11: S11-1 through S11-6

### In Progress
None

### Planned
None

### Test Count by Sprint
| Sprint | New Tests | Cumulative |
|--------|-----------|------------|
| 0 | 0 | 0 |
| 1 | 7 | 7 |
| 2 | 17 | 24 |
| 3 | 11 | 35 |
| 4 | 15 | 50 |
| 5 | 9 | 59 |
| 6 | 7 | 66 |
| 7 | 64 | 130 |
| 8 | 33 | 163 |
| 9 | 9 | 172 |

---

## Cross-Sprint Dependency Map
1. Sprint 0 blocks all implementation sprints.
2. Sprint 1 blocks Sprints 2–6 core development.
3. Sprints 2 and 3 both feed Sprint 4 retrieval quality.
4. Sprint 4 blocks Sprint 5 user experience completion.
5. Sprint 6 can start partially in parallel with late Sprint 5.
6. Sprint 7 validates all previous sprint outcomes.

---

## Success Metrics — Status
1. Security: zero unauthorized chunk retrieval in test suite. ✓ PASSED
2. Grounding: 100% answer payloads include citation and confidence fields. ✓ PASSED
3. Reliability: scheduled jobs complete successfully at target rate. ✓ PASSED (scheduler non-fatal startup, tested)
4. Performance: chunking <500ms; 20 concurrent list requests median <200ms. ✓ PASSED
5. Operability: audit trail for ingest, crawl, query, admin actions. ✓ PASSED

---

## Change Control for This Board
1. This is the execution board derived from the canonical architecture plan.
2. Update statuses and stories in this file each sprint review.
3. Any scope change must be reflected in both plan.md and this board in the same PR.

---

## Re-Scope Delivery (2026)

The platform was re-scoped to a local-first, anonymous multimodal support
chatbot with offline ingestion. Delivered changes against the Sprint 0–7
baseline above:

- **Anonymous chat surface.** Removed login/RBAC/admin/users/sources/search/jobs/
  audit endpoints from the API; the backend now registers only `health` and
  `chat`. The chat route passes no principal and applies no per-user retrieval
  filter.
- **Multimodal input.** `POST /api/v1/chat` accepts optional base64 image input;
  generation routes to `qwen2.5` (text) or `qwen2.5vl` (vision) via Ollama.
- **Offline ingestion.** Knowledge is loaded out of band by `scripts.ingest`,
  driven by `knowledge_sources.yaml` (folders + URLs). The tool dedups by source
  locator and handles new / replaced / skipped / pruned documents.
- **Scheduler off by default.** `scheduler_enabled=False`; periodic refresh is
  done by running `scripts.ingest` on an OS schedule rather than in-process jobs.
- **Single Streamlit Chat page.** No login; sidebar exposes only the API base URL.
- **Documentation refresh.** Root guides (`README`, `DEPLOYMENT_GUIDE`,
  `ADMIN_GUIDE` → Knowledge & Ingestion Admin Guide, `USER_GUIDE` → Chat User
  Guide, `HELP_GUIDE`) and `docs/` references (`API`, `ARCHITECTURE`,
  `OPERATIONS`, `SECURITY`, `SECURE_CODING_CHECKLIST`, `RELEASE_READINESS`,
  `DEVELOPMENT_WORKFLOW`) updated to the anonymous chatbot model.

Classification labels are retained as **ingestion-time metadata** only; they are
no longer a query-time access gate. The `RBACService`/`AuditService` code remains
in the repository but is off the anonymous chat path.

---

## Post-Sprint Delivery (2026-06-27)

Operational improvements and crawler scoping shipped outside the sprint cadence.

### A — Per-source crawler `scope` field

Prevents documentation-portal crawls from wandering into unrelated publications, the portal home, search pages, and faceted-filter traps.

**Changed files:**
- `knowledge_sources.yaml` — added `scope: document` to all four Fluid Topics sources; compatibilitymatrix sources use the default `domain`.
- `scripts/ingest.py` (`UrlConfig`) — new `scope: str = "domain"` field; validated (`domain`/`document`) in `_load_config`; included in dry-run log.
- `backend/app/services/ingestion/web_crawler.py` — `WebCrawler.__init__` accepts `scope`; `_run_bfs` resets per-crawl state, seeds document slugs at depth 0 in `document` mode, calls `_link_allowed` instead of `_is_allowed`; new helpers `_link_allowed`, `_seed_document_slugs`, `_doc_slug`, `_is_trap`; warning logged (`crawl_document_scope_no_slugs`) when no reader links are found at depth 0.
- `backend/app/jobs/crawl_jobs.py` — `run_crawl_for_source` accepts `scope` param; threads it to `WebCrawler`; included in `crawl_config_resolved` log.
- `backend/tests/unit/test_web_crawler.py` — 5 new `document`-scope tests (follows in-document pages only; blocks traps + other publications; `domain` scope unchanged; zero-slug warning via `structlog.testing.capture_logs`).

**Test delta:** 5 new unit tests. Suite: 176 passed.

### B — Deploy automation fixes

Closed gaps where `deploy.ps1 -Mode Setup` could fail on a fresh machine and where crawl logs appeared to stall.

**Changed files:**
- `scripts/ensure_db.py` (NEW) — idempotent `EnterpriseKnowledgeHub` database creation; connects to `master`, validates DB name regex, prints `DATABASE_CREATED`/`DATABASE_EXISTS`.
- `scripts/check_sql.py` (NEW) — SQL connectivity probe against `master`; replaces a fragile inline PowerShell `-c` one-liner.
- `deploy/EKH.Common.psm1` — `Invoke-EkhPython -PassThruOutput` now uses `2>&1` to merge stderr (structured JSON crawl logs) into the live output stream, fixing the "stuck at ingestion" symptom where logs appeared only at the end. Also sets `PYTHONUNBUFFERED=1`. `Test-SqlConnection` now calls `scripts.check_sql` against `master`.
- `deploy.ps1` — Phase 4 (`Invoke-PhaseMigrations`) runs `ensure_db` before Alembic; Phase 3 (`Invoke-PhaseEnv`) error guidance updated; `Invoke-PhaseModels` Ollama model regex fixed (`\s:` suffix) to prevent `qwen2.5` matching `qwen2.5vl`; `Invoke-Start` adds a non-fatal SQL Server reachability check and uses venv Python for the frontend dependency install and Streamlit launch.

### C — `.env` tuning

Raised operational defaults in `backend/.env` (and the repo-root copy) to suit large documentation-portal crawls:

| Setting | Old default (code) | New `.env` value |
|---------|--------------------|-----------------|
| `CRAWLER_MAX_DEPTH` | `3` | `10` |
| `CRAWLER_MAX_PAGES_PER_RUN` | `500` | `5000` |
| `OLLAMA_TIMEOUT_SECONDS` | `120` | `500` |
| `CRAWLER_RENDER_WAIT_MS` | `15000` | `8000` |
