# Operations Guide

This guide covers running, configuring, and operating the Enterprise Knowledge
Hub backend. The platform is local-first: SQL Server, Qdrant, Ollama, and the
embedding model all run within the local environment.

## Prerequisites

- Python 3.12
- Microsoft SQL Server with the ODBC Driver 18 for SQL Server
- Qdrant (local standalone) on `localhost:6333`
- Ollama on `localhost:11434` with the `qwen2.5` (chat) and `qwen2.5vl`
  (vision) models pulled
- BGE-M3 embedding model available locally (`BAAI/bge-m3`)

## Configuration

Settings are defined in `app/config.py` (Pydantic settings) and may be
overridden by environment variables or a `.env` file. Key settings:

### Application
| Setting | Default | Notes |
|---------|---------|-------|
| `app_env` | `development` | Deployment environment. |
| `log_level` | `INFO` | Structured-log verbosity. |
| `api_host` / `api_port` | `0.0.0.0` / `8000` | API bind address. |
| `cors_allow_origins` | `http://localhost:8501` | Streamlit frontend origin. |

### SQL Server
| Setting | Default |
|---------|---------|
| `sql_server` | `localhost` |
| `sql_database` | `EnterpriseKnowledgeHub` |
| `sql_driver` | `ODBC Driver 18 for SQL Server` |
| `sql_trusted_connection` | `yes` |
| `sql_user` | `` (empty; used when `sql_trusted_connection=no`) |
| `sql_password` | `` (empty; used when `sql_trusted_connection=no`) |
| `sql_encrypt` | `yes` |
| `sql_trust_server_certificate` | `yes` |

### Qdrant
| Setting | Default |
|---------|---------|
| `qdrant_host` / `qdrant_port` | `localhost` / `6333` |
| `qdrant_collection` | `enterprise_chunks` |

### Embeddings
| Setting | Default |
|---------|---------|
| `embedding_model` | `BAAI/bge-m3` |
| `embedding_dim` | `1024` |
| `embedding_batch_size` | `32` |
| `embedding_cache_dir` | `./models` |
| `embedding_use_fp16` | `False` |

### LLM (Ollama)
| Setting | Default |
|---------|---------|
| `ollama_base_url` | `http://localhost:11434` |
| `ollama_model` | `qwen2.5` (chat) |
| `ollama_vision_model` | `qwen2.5vl` (image input) |
| `ollama_keep_alive` | `30m` (model resident time; `-1` keeps it loaded) |
| `ollama_timeout_seconds` | `500` |

### LLM generation options
| Setting | Default | Operational guidance |
|---------|---------|----------------------|
| `llm_temperature` | `0.1` | Higher = more varied wording, lower = more factual/repeatable. Keep low for grounded support answers. |
| `llm_top_p` | `0.9` | Nucleus sampling cutoff; lower narrows token choices. |
| `llm_top_k` | `40` | Top-K sampling bound; lower = more deterministic. |
| `llm_num_predict` | `2048` | Max output tokens. Raising it increases worst-case latency; lower it to cap answer length. |
| `llm_repeat_penalty` | `1.1` | Raise to suppress repetition. |
| `llm_seed` | `-1` | `-1` = random per call. Pin to a fixed integer for reproducible evaluation runs. |
| `llm_system_prompt_rag` | *(empty)* | Override grounded-answer system prompt; empty = built-in default. Fallback directive always appended. |
| `llm_system_prompt_chat` | *(empty)* | Override conversational system prompt; empty = built-in default. Fallback directive always appended. |

### Retrieval
| Setting | Default |
|---------|---------|
| `retrieval_dense_limit` | `50` |
| `retrieval_bm25_limit` | `50` |
| `retrieval_rrf_k` | `60` |
| `reranker_top_n` | `5` |
| `context_max_tokens` | `3000` |

### Resilience & retry
| Setting | Default | Effect |
|---------|---------|--------|
| `max_retry_attempts` | `3` | Attempts for transient infra calls. |
| `retry_base_delay_seconds` | `1.0` | Base for exponential backoff (±20% jitter). |

### Scheduler & background jobs
| Setting | Default | Effect |
|---------|---------|--------|
| `scheduler_enabled` | `False` | Master switch for background jobs. **Keep off** for the chat deployment; ingestion is run manually via `scripts.ingest`. |
| `file_monitor_debounce_seconds` | `1.0` | Debounce window for file events (only if enabled). |
| `file_monitor_poll_seconds` | `5.0` | Folder-event drain interval (only if enabled). |
| `website_recrawl_hour` | `2` | Daily website re-crawl (only if enabled). |
| `reconciliation_hour` | `3` | Daily SQL↔Qdrant reconciliation (only if enabled). |
| `cleanup_hour` | `4` | Daily retention cleanup (only if enabled). |
| `cleanup_retention_days` | `90` | Age threshold for cleanup. |

### Web crawler
Controls the offline ingestion crawler (`scripts.ingest` URL sources). These settings apply per-crawl-run; the `scope` field in `knowledge_sources.yaml` is separate and controls which links are followed (see the [Admin Guide §3.2](../ADMIN_GUIDE.md#32-assigning-multiple-website-sources-urls)).

| Setting | Default | Notes |
|---------|---------|-------|
| `crawler_timeout_ms` | `30000` | Per-page navigation timeout (ms). Raise for slow / JS-heavy pages. |
| `crawler_rate_limit_seconds` | `0.5` | Polite delay between page fetches. |
| `crawler_max_depth` | `3` | Maximum link-hop depth. The shipped `.env` overrides this to **`10`** for documentation portals with deep topic trees. |
| `crawler_max_pages_per_run` | `500` | Page budget per source URL. The shipped `.env` overrides this to **`5000`**. Once reached, the crawl stops cleanly (no error) — remaining queued URLs are silently dropped. |
| `crawler_user_agent` | `EnterpriseKnowledgeHub/1.0` | HTTP `User-Agent` sent with every request. |
| `crawler_render_wait_ms` | `15000` | Extra wait (ms) for JavaScript-rendered (SPA) pages after DOM load. The shipped `.env` overrides this to **`8000`**. Set to `0` to disable. |

## Running

From `backend/`:

```powershell
# Create / activate the virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .

# Run the API
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Database schema is managed by Alembic migrations under
`app/data/sql/migrations/`.

### Tuning generation / baking a custom model

Answer style is controlled by the `llm_*` settings above and takes effect on
backend restart — no re-ingestion is required. To persist a tuned system prompt
and parameters into a named Ollama model, generate a `Modelfile` from the
current configuration and build it:

```powershell
$env:PYTHONPATH = "backend"
python -m scripts.create_modelfile          # writes Modelfile + prints the build command
ollama create enterprise-assistant -f Modelfile
```

Then set `OLLAMA_MODEL=enterprise-assistant` and restart the backend. Runtime
`llm_*` settings still layer on top of the baked model. See the
[Knowledge & Ingestion Admin Guide](../ADMIN_GUIDE.md) §8.3–§8.4.

### Latency: model load and reloads

The dominant source of slow responses is Ollama loading a model into memory.
The first request after idle pays the full load cost (seconds for the chat
model, tens of seconds for the vision model). Alternating text and image
requests can also force repeated reloads if both models do not fit in memory.
Mitigations:

- `ollama_keep_alive` (default `30m`, `-1` keeps loaded indefinitely) keeps a
  model resident between requests so only the first request pays the load cost.
- Run a warm-up request after startup to pre-load the model.
- Benchmark real latency with `python -m scripts.benchmark_ollama` (add
  `--vision` to include the image path); it separates warm-up from steady-state.
- Invalid images are rejected by Ollama with a 400 and surfaced immediately as a
  validation error (no retries), so a bad attachment fails fast and clearly.


## Offline Ingestion (primary operational task)

Knowledge is loaded out of band from the chat API. Edit
`knowledge_sources.yaml` (folders + URLs) at the repo root, then run from the
repo root with `backend` on `PYTHONPATH`:

> A `.env` must exist at the **repo root** (a copy of `backend\.env`), or
> ingestion falls back to built-in defaults and cannot connect. See
> [Deployment Guide](DEPLOYMENT_GUIDE.md) §4.4.

Each URL entry supports three fields: `url`, `depth` (link-hop limit), and
`scope` (`domain` or `document`). Use `scope: document` for documentation
portals (e.g. Fluid Topics) to prevent the crawler wandering into unrelated
publications or search pages. See the [Admin Guide §3.2](../ADMIN_GUIDE.md#32-assigning-multiple-website-sources-urls) for details.

```powershell
$env:PYTHONPATH = "backend"
python -m scripts.ingest --dry-run      # preview without writing
python -m scripts.ingest                # ingest / refresh the index
```

The tool dedups by source locator, replaces changed documents in place, skips
unchanged ones, and prunes documents whose files were deleted. It prints a
summary: `N new | M replaced | P skipped | Q pruned | R urls | S failed`.
Schedule it with Windows Task Scheduler (or cron) for periodic refreshes — see
the [Knowledge & Ingestion Admin Guide](../ADMIN_GUIDE.md).

### Recommended operating cadence

- Business-critical knowledge: run every 4-6 hours.
- General knowledge bases: run daily.
- Low-change archives: run weekly.
- Always run an on-demand ingestion after major document drops or URL source changes.

### Ownership model (required)

- `Primary operator`: owns ingestion schedule, daily checks, and first response.
- `Backup operator`: covers when primary is unavailable.
- `Engineering escalation`: investigates parser/embedding/runtime defects.
- `Product/data owner`: approves source additions/removals in `knowledge_sources.yaml`.

Document the named people and escalation contacts in your team runbook.

### Operations ownership register (fill before go-live)

| Role | Name | Backup | Contact | Responsibility |
|------|------|--------|---------|----------------|
| Primary operator | | | | Runs scheduled ingestion and daily checks. |
| Backup operator | | | | Covers ingestion operations when primary is unavailable. |
| Engineering escalation | | | | Handles parser/embedding/Ollama/Qdrant failures. |
| Product/data owner | | | | Approves source updates and priority refreshes. |

### Ingestion run log template

| Date/time | Trigger (scheduled/manual) | Command | Summary (`new/replaced/skipped/pruned/urls/failed`) | Outcome (Success/Fail) | Follow-up action |
|-----------|-----------------------------|---------|------------------------------------------------------|------------------------|------------------|
| | | `python -m scripts.ingest` | | | |

## Background Jobs (optional, off by default)

The chat deployment runs with `scheduler_enabled=False`. When the scheduler is
explicitly enabled, `AppScheduler` starts on app startup and registers:

| Job | Trigger | Purpose |
|-----|---------|---------|
| Drain folder events | interval (`file_monitor_poll_seconds`) | Ingest queued file-monitor events. |
| Website re-crawl | cron `website_recrawl_hour` | Re-crawl enabled website sources. |
| Reconciliation | cron `reconciliation_hour` | Repair SQL↔Qdrant drift. |
| Cleanup / retention | cron `cleanup_hour` | Delete old jobs and resolved dead-letter events. |

The scheduler degrades gracefully: startup failures are logged and non-fatal,
and each job isolates per-item failures so one bad source/event does not stop
the run. For the anonymous chatbot, prefer running `scripts.ingest` on an OS
schedule instead of enabling the in-process scheduler.

## Dead-Letter Handling

Folder-ingestion and crawl events that fail (after retries) are written to the
`FailedEvents` table instead of being silently dropped. Inspect and resolve
them directly in SQL Server (the table records type, payload, error, retry
count, and timestamps). Resolved events older than `cleanup_retention_days`
are hard-deleted by the cleanup job when the scheduler is enabled.

## Monitoring

- **Liveness**: `GET /health`.
- **Readiness**: `GET /api/v1/health/detail` (verifies SQL Server and Qdrant).
- **Metrics**: the in-process `MetricsCollector` records counters for ingestion,
  search (including fallback rate), crawl, and retries; these surface in the
  structured logs.
- **Logs**: structured JSON with correlation IDs. Filter by `X-Correlation-Id`
  to follow a single request end to end.

### Alert thresholds (minimum baseline)

- Health/readiness: alert if `/health` or `/api/v1/health/detail` fails for 5 consecutive checks.
- Ingestion failures: alert when `S failed > 0` in ingestion summary.
- Staleness: alert if no successful ingestion run in the last 24 hours (or your agreed cadence window).
- Model/runtime: alert on repeated Ollama or Qdrant connectivity failures (3 consecutive retries).

## Testing

From `backend/`:

```powershell
# Full unit + integration suite
.\.venv\Scripts\python.exe -m pytest -q

# Stub-based end-to-end pipeline tests
.\.venv\Scripts\python.exe -m pytest -m e2e

# Stub-based load / concurrency tests
.\.venv\Scripts\python.exe -m pytest -m load
```

The `e2e` and `load` suites use in-memory stubs and require no external
infrastructure.

## Troubleshooting

| Symptom | Likely cause | Action |
|---------|--------------|--------|
| `503` on `/health/detail` | SQL or Qdrant unreachable | Verify services are up and connection settings. |
| Ingestion stuck `processing` | Embedding/parse failure | Check logs; inspect `ProcessingJobs` and dead-letter. |
| Repeated `retry_attempt` logs | Transient infra instability | Confirm Ollama/Qdrant health; tune retry settings. |
| Folder events not ingested | Scheduler disabled or path unreadable | Run `scripts.ingest`; check folder permissions. |
| Crawl failures in dead-letter | Site unreachable / blocked | Inspect `FailedEvents`; re-run ingestion after fix. |
| Image questions ignored | `qwen2.5vl` not pulled | `ollama pull qwen2.5vl`; confirm Ollama is running. |
