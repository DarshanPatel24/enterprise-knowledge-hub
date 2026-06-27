# Architecture

Enterprise Knowledge Hub is a local-first, **anonymous** multimodal support
chatbot. A separate offline step ingests enterprise documents and websites and
indexes them with hierarchical semantic chunking; the chat API answers questions
(optionally with an attached image) using grounded retrieval-augmented
generation. No enterprise content leaves the local environment: all models (LLM,
embeddings, optional reranker) and stores run locally. There is no login and no
per-user access control at query time.

## Technology Stack

| Concern            | Technology                                  |
|--------------------|---------------------------------------------|
| API / runtime      | FastAPI + Python 3.12                       |
| System of record   | Microsoft SQL Server (SQLAlchemy + pyodbc)  |
| Vector store       | Qdrant (local standalone, COSINE, 1024-dim) |
| LLM runtime        | Ollama (`qwen2.5` chat, `qwen2.5vl` vision) at `localhost:11434` |
| Embeddings         | BGE-M3 (`BAAI/bge-m3`, dim 1024)            |
| Frontend           | Streamlit (single Chat page)                |
| Doc parsing        | PyMuPDF, python-docx, python-pptx, openpyxl |
| Web crawling       | Playwright (offline ingestion only)         |
| File monitoring    | Watchdog (optional; scheduler off by default) |
| Scheduling         | APScheduler 3.x (disabled by default)       |

## Clean Architecture Layers

The backend follows clean architecture with a strict, one-directional
dependency flow:

```
domain  ->  data  ->  repositories  ->  services  ->  api
                                   \->  jobs
```

- **domain** (`app/domain/`): Pure, framework-free entities and value objects
  (`Document`, `Chunk`, `User`, `Role`, `FailedEvent`, search/job DTOs).
- **data** (`app/data/`): Persistence detail. SQLAlchemy models
  (`app/data/sql/models.py`), connection/session management, Qdrant client and
  `VectorStore` wrapper.
- **repositories** (`app/repositories/`): The only place that issues database
  queries. Each returns pure domain entities, hiding ORM details.
- **services** (`app/services/`): Business orchestration. No direct DB access —
  services depend on repositories.
- **api** (`app/api/v1/routes/`): Thin HTTP handlers. No business logic; they
  resolve dependencies and delegate to services.
- **jobs** (`app/jobs/`): Background workers (file monitoring, scheduled crawl,
  reconciliation, cleanup) composed via `session_scope`.

Cross-cutting concerns live in `app/core/` (logging, exceptions, security,
retry, metrics) and composition happens in `app/dependencies.py`.

### Design Patterns

- **Dependency Injection** — FastAPI `Depends` wires repositories and services;
  `app/dependencies.py` is the composition root.
- **Repository Pattern** — all persistence access goes through repositories.
- **Service Layer Pattern** — services orchestrate domain logic.
- **No business logic in routes** and **no SQL in services**.

## Component Map

### API surface (`app/api/v1/routes/`)
`health`, `chat`. See [API.md](API.md) for the full endpoint reference. The
backend registers only these two routers; the chat route is anonymous.

### Dormant route policy

Additional route modules from the pre re-scope platform still exist in the
repository (`documents`, `sources`, `search`, `jobs`, `audit`, `admin`) for
historical traceability, but they are **not registered** in `app/main.py` and
are therefore out of the deployed API surface. Treat these modules as dormant
code:

- Do not import or re-register dormant routers in production without an approved
  scope decision.
- Keep public docs and release gates aligned to the deployed surface
  (`health`, `chat`).
- Any proposal to re-activate dormant routes must include architecture, security,
  and product sign-off in the same change.

### Services (`app/services/`)
- **ingestion**: `IngestionOrchestrator`, `SemanticChunker`, `ParserDispatcher`/
  `HtmlParser`, `EmbeddingService`, `FileMonitor`, `WebCrawler`,
  `CrawlOrchestrator`. Driven by the offline `scripts.ingest` tool.
  `WebCrawler` accepts a `scope` parameter (`domain` or `document`): `domain`
  follows any same-domain link; `document` seeds document slugs from the start
  publication page and restricts the BFS to those document families, blocking
  search, faceted-filter traps, and other publications — designed for
  documentation portals such as Fluid Topics.
- **retrieval**: `HybridSearchService`, `Reranker`, `ContextBuilder`.
- **generation**: `ChatGenerator` / `AnswerGenerator`, `OllamaClient`,
  `PromptTemplate`. `PromptTemplate` accepts configurable system prompts
  (env-driven) while always appending the non-overridable no-evidence fallback
  directive; `OllamaClient` sends a generation `options` block (temperature,
  top_p, top_k, num_predict, repeat_penalty, seed).
- **security**: `RBACService`, `AuditService` — present in the codebase but
  **not on the anonymous chat path** (the chat flow passes no principal and
  applies no retrieval filter). They support offline/operational use.

### Repositories (`app/repositories/`)
`user`, `role`, `document`, `chunk`, `folder_source`, `website_source`,
`crawl_job`, `processing_job`, `audit`, `failed_event`.

### Background jobs (`app/jobs/`)
- `scheduler.py` — `AppScheduler` registers the folder-event drain (interval)
  and daily cron jobs.
- `ingestion_jobs.py` — `process_folder_event`, `drain_folder_events`.
- `crawl_jobs.py` — `run_crawl_for_source(source_id, *, settings, vector_store, user_id, scope)`, `_write_crawl_dead_letter`. The `scope` parameter (`domain`/`document`) is threaded to `WebCrawler` and logged in `crawl_config_resolved`.
- `reconciliation_jobs.py` — `reconcile_sql_qdrant`.
- `cleanup_jobs.py` — `cleanup_old_processing_jobs`,
  `cleanup_resolved_failed_events`, `run_cleanup`.

## Data Stores and Consistency

SQL Server is the **system of record**; Qdrant is a **retrieval projection**.
Ingestion writes documents and chunks to SQL Server first, then upserts vectors
to Qdrant. Both writes are idempotent and keyed by stable identifiers, so
re-ingestion reconciles rather than duplicates. A scheduled reconciliation job
(`reconcile_sql_qdrant`) repairs drift between the two stores.

## Ingestion Pipeline

Ingestion runs **offline**, out of band from the chat API, via the
`scripts.ingest` tool that reads `knowledge_sources.yaml` (folders + URLs):

```
parse -> chunk (hierarchical, semantic) -> embed (BGE-M3) -> persist (SQL) ->
index (Qdrant)
```

`IngestionOrchestrator.ingest_file()` runs the pipeline for a single file. Each
document is keyed by its **source locator** (path or URL): unchanged files are
skipped, changed files have their old vectors and chunks deleted and are
re-ingested under the same document (so the index never bloats), and documents
whose files no longer exist are pruned. Failures mark the document failed and
raise a typed error; folder-driven failures are written to the dead-letter table.

### Setup scripts (`scripts/`)
Key helper scripts that support deployment and operations:

- `scripts/ingest.py` — offline ingestion entry point; reads `knowledge_sources.yaml` (folders + URLs with `depth` and `scope`).
- `scripts/ensure_db.py` — idempotently creates the `EnterpriseKnowledgeHub` SQL Server database (connects to `master`, bracket-quotes the `CREATE DATABASE` statement). Safe to re-run. Called by `deploy.ps1 -Mode Setup` before migrations.
- `scripts/check_sql.py` — lightweight SQL connectivity probe; connects to `master` and runs `SELECT 1`. Used by `deploy.ps1` to validate credentials before setup proceeds.
- `scripts/init_qdrant.py` — creates the `enterprise_chunks` Qdrant collection.
- `scripts/smoke_test.py` — end-to-end stack health check (SQL + Qdrant + Ollama + embedding + chat round-trip).
- `scripts/seed_roles.py`, `scripts/seed_admin.py` — idempotent data seeding.

## Retrieval & Generation Pipeline

```
dense retrieval -> BM25 -> RRF fusion -> rerank (optional) -> context assembly ->
grounded local generation -> citation + confidence
```

The anonymous chat path passes no principal, so retrieval applies **no
user-level RBAC or classification filter** — the hybrid search functions receive
`None` filters and consider all indexed content. `ChatGenerator.answer()`
assembles context, selects the text model (`qwen2.5`) or vision model
(`qwen2.5vl`) depending on whether an image was attached, and returns the
mandated fallback verbatim when no evidence exists:

> I could not find this information in the enterprise knowledge base.

### Generation configuration

Generation behaviour is configurable without code changes, via `Settings`
(`app/config.py`) wired through `app/dependencies.py`:

- **System prompts.** `LLM_SYSTEM_PROMPT_RAG` and `LLM_SYSTEM_PROMPT_CHAT`
  override the built-in personas for grounded and conversational answers. An
  empty value falls back to the built-in default. `PromptTemplate` always
  appends the mandatory no-evidence fallback directive after the configured
  prompt, so the no-hallucination contract **cannot** be removed by
  customization.
- **Sampling parameters.** `LLM_TEMPERATURE`, `LLM_TOP_P`, `LLM_TOP_K`,
  `LLM_NUM_PREDICT`, `LLM_REPEAT_PENALTY`, and `LLM_SEED` are assembled into the
  Ollama request `options` block by `OllamaClient`. The default temperature of
  `0.1` biases the model toward factual, repeatable answers suited to grounded
  RAG.
- **Model residency / latency.** `OLLAMA_KEEP_ALIVE` (default `30m`, `-1` keeps
  the model loaded indefinitely) is sent as the request `keep_alive` field so a
  model stays resident between requests. This avoids the dominant latency cost —
  loading a model into memory — on every call after the first. Operators can
  measure cold vs steady-state latency with `scripts.benchmark_ollama`.

### Model adaptation roadmap

The system supports progressive levels of model adaptation:

- **Tier 1 — Prompt + parameters (implemented).** Env-driven system prompts and
  sampling options, applied at runtime. No model rebuild required.
- **Tier 2 — Baked Ollama model (implemented).** `scripts.create_modelfile`
  emits an Ollama `Modelfile` (`FROM` / `SYSTEM` / `PARAMETER`) from the current
  settings, which operators can `ollama create` into a named model. Runtime
  Tier 1 settings still layer on top.
- **Tier 3 — Fine-tuning (out of current scope).** LoRA/QLoRA adapter training
  (e.g. Unsloth/Axolotl) on labeled enterprise Q&A, exported to GGUF and loaded
  via an `ADAPTER` Modelfile. This requires curated training data and GPU
  resources and is intentionally not part of the current local-first build.

## Resilience

- **Retry with backoff** (`app/core/retry.py`): transient infrastructure calls
  (Ollama generation, Qdrant upsert/search) retry with exponential backoff and
  jitter, controlled by `max_retry_attempts` and `retry_base_delay_seconds`.
  `OllamaClient` distinguishes failure classes so retries are spent only where
  they help: an Ollama **4xx** (e.g. a rejected/invalid image) raises
  `ValidationError` → HTTP 400 and is **not** retried, while connection errors,
  timeouts, and **5xx** raise `InfrastructureError` → HTTP 503 and are retried.
- **Dead-letter** (`FailedEvents`): folder ingestion and crawl events that
  exhaust retries are persisted for operator inspection and resolution.
- **Metrics** (`app/core/metrics.py`): a thread-safe in-process
  `MetricsCollector` tracks ingestion/search/crawl/retry counters for
  operational logging.
- **Cleanup/retention** (`cleanup_jobs.py`): an optional job (only when the
  scheduler is enabled) hard-deletes old completed processing jobs and resolved
  dead-letter events.

## Observability

Structured JSON logging with per-request correlation IDs
(`CorrelationIdMiddleware`). Secrets and full document contents are never
logged. Domain exceptions are mapped to HTTP status codes centrally in
`app/main.py`.
