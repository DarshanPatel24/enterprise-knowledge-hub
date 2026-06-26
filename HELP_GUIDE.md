# Help Guide — Enterprise Knowledge Hub

> **What this is.** A complete reference for the chatbot: what it is, how it works, the chat screen, the API, every configuration setting, the offline ingestion tools, troubleshooting, a glossary, and a command cheat-sheet. For task-focused walkthroughs, use the [Chat User Guide](USER_GUIDE.md), the [Knowledge & Ingestion Admin Guide](ADMIN_GUIDE.md), and the [Deployment Guide](DEPLOYMENT_GUIDE.md).

---

## 1. What the product is

A **local-first, anonymous, multimodal technical-support chatbot**. Users ask questions (optionally with a screenshot) and receive grounded answers with citations and a confidence score, drawn only from documents and web pages your organization has ingested. There is no login and no user management. Knowledge is added by a separate, offline ingestion step.

**Key characteristics**

- **Local-first:** SQL Server, Qdrant, Ollama, and the embedding model all run on your own machines. No cloud services.
- **Anonymous:** no authentication; every request is processed the same way.
- **Grounded:** answers use only retrieved enterprise context; when there is no evidence the bot returns an exact fallback message.
- **Multimodal:** accepts text and an optional image (screenshot) per message.
- **Offline ingestion:** content is embedded and indexed by running `scripts.ingest`, not by automatic crawling.

---

## 2. How it works

```mermaid
flowchart LR
    Q[User question<br/>+ optional image] --> EMB[Embed query<br/>BGE-M3]
    EMB --> DENSE[Dense vector search<br/>Qdrant]
    Q --> BM25[Lexical search<br/>BM25 over chunks]
    DENSE --> FUSE[Reciprocal Rank Fusion]
    BM25 --> FUSE
    FUSE --> RR[Optional rerank / top-N]
    RR --> GEN[Generate answer<br/>Ollama qwen2.5 / qwen2.5vl]
    GEN --> OUT[Answer + citations + confidence]
```

1. The question is embedded with **BGE-M3** and used for **dense** vector search in Qdrant.
2. In parallel, a **BM25** lexical search runs over the stored chunks.
3. The two candidate lists are merged with **Reciprocal Rank Fusion (RRF)** and optionally reranked.
4. The top chunks become the **context**. The chat model (`qwen2.5`, or `qwen2.5vl` when an image is attached) writes the answer **using only that context**.
5. If nothing relevant is found, the bot returns the exact fallback string (see §5).

There is **no per-user filtering** at query time — the anonymous path retrieves across all ingested content. Classification is stored as metadata only.

---

## 3. The chat screen

The frontend is a single Streamlit page.

| Element | Purpose |
|---------|---------|
| **"Ask anything…"** input | Type your message and press Enter. |
| **+ (attach)** button in the input | Attach a screenshot (browse or drag-and-drop). Accepts PNG, JPG, JPEG, BMP, WEBP. |
| **📋 Paste screenshot** button | Pastes an image from the clipboard. The image is resized (max width 1280 px) and sent as base64 to the local backend. |
| **Reset** button | Clears the conversation and any staged screenshot, with a tooltip explaining it starts over. |
| Assistant reply | The grounded answer (markdown). |
| **Confidence** caption | e.g. *"Confidence: 0.87"* — strength of supporting evidence (hidden for the fallback). |
| **"Citations (N)"** expander | Table of sources: title, source location, page, section, heading path, score. |
| Fallback warning | Shown when the answer is the exact "could not find" message. |

The backend address comes from the `API_BASE_URL` environment variable (default `http://localhost:8000`); there is no in-app configuration. The page keeps the most recent turns (up to 6) as conversation context. Use **Reset** (or refresh) to start clean.

---

## 4. Feature catalog

- **Text Q&A** grounded in enterprise content with inline `[N]` citations.
- **Image input** (screenshots) interpreted by a local vision model.
- **Citations** with document title, source locator, page, section, heading path, and relevance score.
- **Confidence score** per answer.
- **Exact fallback** when there is no evidence — no hallucination.
- **Multi-turn** conversation (recent turns retained).
- **Offline ingestion** of folders and URLs with replace-on-change and pruning.

---

## 5. Answer format and the fallback

The chat model chooses the answer shape from the user's intent:

- **Problem / error / how-to** → a **numbered, step-by-step** procedure under short headings, with fenced code blocks for commands.
- **Informational question** → a **concise grounded answer** (short paragraph or bullets), no invented steps.

Claims cite bracketed source numbers like `[1]`, matching the citation list. When the context does not contain the answer, the model returns **exactly**:

```
I could not find this information in the enterprise knowledge base.
```

In that case the response sets `fallback_used = true` and `confidence = 0.0`.

---

## 6. Complete API reference

Base URL: `http://localhost:8000`. **No authentication** — all endpoints are anonymous. Every response carries an `X-Correlation-Id` header for tracing. Errors use a consistent JSON shape: `{ "detail": "<message>" }` with an appropriate HTTP status.

### 6.1 Health

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/health` | Liveness — returns OK if the API process is up. |
| GET | `/api/v1/health/detail` | Readiness — reports a `dependencies` section for `sql_server` and `qdrant`. |

### 6.2 Chat

```
POST /api/v1/chat
Content-Type: application/json
```

**Request body (`ChatRequest`)**

| Field | Type | Required | Constraints | Description |
|-------|------|----------|-------------|-------------|
| `message` | string | yes | 1–4000 chars | The user's question. |
| `history` | array of `{role, content}` | no | ≤ 20 items | Prior turns. `role` is `"user"` or `"assistant"`; `content` 1–8000 chars. |
| `image_b64` | string \| null | no | — | Base64-encoded PNG of an attached image (no data-URI prefix). |
| `top_k` | integer | no | 1–50 (default 10) | Number of retrieval candidates. |

**Response body (`ChatResponse`)**

| Field | Type | Description |
|-------|------|-------------|
| `answer` | string | The generated answer (or the exact fallback). |
| `citations` | array of `CitationResponse` | Sources behind the answer. |
| `confidence` | float | 0.0–1.0; 0.0 when the fallback is used. |
| `fallback_used` | boolean | True when the answer is the mandated fallback. |

**`CitationResponse`**: `title` (string), `source_locator` (string), `page_number` (int \| null), `section_name` (string \| null), `heading_path` (string \| null), `score` (float).

**Example**

```bash
curl -X POST http://localhost:8000/api/v1/chat ^
  -H "Content-Type: application/json" ^
  -d "{\"message\": \"How do I restart the indexing service?\", \"history\": [], \"image_b64\": null, \"top_k\": 10}"
```

> The older governed endpoints (documents, sources, search, jobs, audit, admin, users/roles) are **not** part of this product. The API surface is health + chat only.

---

## 7. Configuration reference (`backend\.env`)

Settings are read from environment variables (case-insensitive). Defaults shown.

### Application
| Variable | Default | Purpose |
|----------|---------|---------|
| `APP_NAME` | `Enterprise Knowledge Hub` | Display name. |
| `APP_ENV` | `development` | Environment label. |
| `LOG_LEVEL` | `INFO` | Logging verbosity. |
| `API_HOST` / `API_PORT` | `0.0.0.0` / `8000` | Backend bind address/port. |

### SQL Server
| Variable | Default | Purpose |
|----------|---------|---------|
| `SQL_SERVER` | `localhost` | Server name/host. |
| `SQL_DATABASE` | `EnterpriseKnowledgeHub` | Database name. |
| `SQL_DRIVER` | `ODBC Driver 18 for SQL Server` | ODBC driver (must match installed). |
| `SQL_TRUSTED_CONNECTION` | `yes` | `yes` = Windows integrated auth; `no` = SQL Server auth (uses `SQL_USER`/`SQL_PASSWORD`). |
| `SQL_USER` | *(empty)* | SQL login name; used only when `SQL_TRUSTED_CONNECTION=no`. |
| `SQL_PASSWORD` | *(empty)* | SQL login password; used only when `SQL_TRUSTED_CONNECTION=no`. |
| `SQL_ENCRYPT` | `yes` | TLS for the SQL connection. |
| `SQL_TRUST_SERVER_CERTIFICATE` | `yes` | Trust self-signed certs (local/dev). |

### Qdrant
| Variable | Default | Purpose |
|----------|---------|---------|
| `QDRANT_HOST` / `QDRANT_PORT` | `localhost` / `6333` | Qdrant address. |
| `QDRANT_COLLECTION` | `enterprise_chunks` | Vector collection name. |

### Embeddings (BGE-M3)
| Variable | Default | Purpose |
|----------|---------|---------|
| `EMBEDDING_MODEL` | `BAAI/bge-m3` | Embedding model ID. |
| `EMBEDDING_DIM` | `1024` | Vector dimension (must match the model). |
| `EMBEDDING_BATCH_SIZE` | `32` | Batch size for embedding. |
| `EMBEDDING_CACHE_DIR` | `./models` | Where model weights are cached. |
| `EMBEDDING_USE_FP16` | `false` | Half precision to save memory. |

### Ollama (chat + vision)
| Variable | Default | Purpose |
|----------|---------|---------|
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama endpoint. |
| `OLLAMA_MODEL` | `qwen2.5` | Chat (answer) model. |
| `OLLAMA_VISION_MODEL` | `qwen2.5vl` | Vision (image) model. |
| `OLLAMA_KEEP_ALIVE` | `30m` | How long Ollama keeps a model loaded after a request (`-1` = keep loaded indefinitely). Longer values avoid slow model reloads between questions. |
| `OLLAMA_TIMEOUT_SECONDS` | `120` | Request timeout. |

### LLM generation options

These control *how* the model writes answers. The defaults are tuned for grounded, factual support answers; leave them as-is unless you have a reason to change them.

| Variable | Default | Purpose |
|----------|---------|---------|
| `LLM_TEMPERATURE` | `0.1` | Randomness/creativity. Low = factual and repeatable; higher = more varied wording. |
| `LLM_TOP_P` | `0.9` | Nucleus sampling cutoff. Lower = more focused token choices. |
| `LLM_TOP_K` | `40` | Limits sampling to the top-K tokens. |
| `LLM_NUM_PREDICT` | `2048` | Maximum tokens the model may generate in one answer. |
| `LLM_REPEAT_PENALTY` | `1.1` | Discourages repeating the same phrases. |
| `LLM_SEED` | `-1` | `-1` = random each call. Set a fixed integer for reproducible answers (useful for evaluation). |
| `LLM_SYSTEM_PROMPT_RAG` | *(empty)* | Override the system prompt used for document-grounded answers. Empty = built-in default. |
| `LLM_SYSTEM_PROMPT_CHAT` | *(empty)* | Override the system prompt used for conversational answers. Empty = built-in default. |

> The mandatory *"if the evidence is absent, say you could not find it"* guardrail is always appended automatically and **cannot** be overridden by these prompts. See the [Admin Guide](ADMIN_GUIDE.md) §8.3 for step-by-step tuning.

### Ingestion & retrieval
| Variable | Default | Purpose |
|----------|---------|---------|
| `DEFAULT_DOCUMENT_CLASSIFICATION` | `Internal` | Fallback classification metadata. |
| `MAX_TOKENS_PER_CHUNK` | `512` | Semantic chunk size limit. |
| `INGESTION_TEMP_DIR` | `./data/uploads` | Working directory for ingestion. |
| `RETRIEVAL_DENSE_LIMIT` | `50` | Dense candidate limit. |
| `RETRIEVAL_BM25_LIMIT` | `50` | Lexical candidate limit. |
| `RETRIEVAL_RRF_K` | `60` | RRF fusion constant. |
| `RERANKER_MODEL` | *(empty)* | Optional reranker; empty = off. |
| `RERANKER_TOP_N` | `5` | Top-N after reranking. |
| `CONTEXT_MAX_TOKENS` | `3000` | Max context tokens for generation. |

### Crawler (used by URL ingestion)
| Variable | Default | Purpose |
|----------|---------|---------|
| `CRAWLER_TIMEOUT_MS` | `30000` | Page load timeout. |
| `CRAWLER_RATE_LIMIT_SECONDS` | `0.5` | Delay between requests. |
| `CRAWLER_MAX_DEPTH` | `3` | Max crawl depth ceiling. |
| `CRAWLER_MAX_PAGES_PER_RUN` | `500` | Max pages per run. |
| `CRAWLER_USER_AGENT` | `EnterpriseKnowledgeHub/1.0` | HTTP user agent. |

### Resilience & CORS
| Variable | Default | Purpose |
|----------|---------|---------|
| `MAX_RETRY_ATTEMPTS` | `3` | Retries for transient failures. |
| `RETRY_BASE_DELAY_SECONDS` | `1.0` | Backoff base delay. |
| `CORS_ALLOW_ORIGINS` | `http://localhost:8501` | Allowed browser origins. |

### Scheduler (leave off)
| Variable | Default | Purpose |
|----------|---------|---------|
| `SCHEDULER_ENABLED` | `false` | Keep **false** — the chatbot does not run background jobs; ingestion is run by you. The `FILE_MONITOR_*`, `WEBSITE_RECRAWL_HOUR`, `RECONCILIATION_HOUR`, and `CLEANUP_*` settings only matter if this is on. |

---

## 8. Offline ingestion reference

Knowledge is loaded by `scripts.ingest`, which reads `knowledge_sources.yaml`.

**Manifest (`knowledge_sources.yaml`)**
```yaml
default_classification: Internal
folders:
  - path: "C:/SharePointSync/IT-Runbooks"
    classification: Confidential   # optional
urls:
  - url: "https://intranet.example.com/support/docs"
    depth: 1
```

**Commands** (run from repo root with `$env:PYTHONPATH = "backend"`):

| Command | What it does |
|---------|--------------|
| `python -m scripts.init_qdrant` | Create/verify the Qdrant collection (dim 1024, cosine). |
| `python -m scripts.ingest --dry-run` | Preview changes; write nothing. |
| `python -m scripts.ingest` | Ingest new/changed files + prune deleted ones. |
| `python -m scripts.ingest --no-prune` | Ingest without pruning removed files. |
| `python -m scripts.ingest --config FILE` | Use an alternate manifest. |
| `python -m scripts.create_modelfile` | Bake the current system prompt + generation parameters into an Ollama `Modelfile` (see Admin Guide §8.4). |
| `python -m scripts.smoke_test` | Check SQL, Qdrant, both Ollama models, BGE-M3. |

**Supported file types:** `.pdf`, `.docx`, `.pptx`, `.xlsx`, `.csv`, `.html`, `.htm`, `.png`, `.jpg`, `.jpeg`, `.tiff`.

**Summary line:** `N new | M replaced | P skipped | Q pruned | R urls | S failed`.

See the [Knowledge & Ingestion Admin Guide](ADMIN_GUIDE.md) for full details.

---

## 9. Troubleshooting & FAQ

| Symptom | Cause | Fix |
|---------|-------|-----|
| Chat always returns "could not find" | Nothing relevant ingested, or models not pulled | Add the source to `knowledge_sources.yaml`, run `scripts.ingest`; `ollama pull qwen2.5 qwen2.5vl`. |
| `/api/v1/health/detail` shows qdrant unhealthy | Qdrant down or wrong port | Start Qdrant on `6333`; check `QDRANT_*`. |
| Backend won't start — SQL error | Wrong `SQL_SERVER` or driver | Fix `SQL_SERVER`; install ODBC Driver 18; confirm `SQL_DRIVER`. |
| First ingest/question pauses ~1 min | BGE-M3 downloading | Normal on first use; caches to `models/`. |
| Image attachment ignored | Vision model missing | `ollama pull qwen2.5vl`; check `OLLAMA_VISION_MODEL`. |
| First question after idle is slow | Ollama loading the model into memory (one-off) | Normal; keep models resident with `OLLAMA_KEEP_ALIVE` and warm up after startup (admin guide §8.5). Benchmark with `scripts.benchmark_ollama`. |
| Chat returns "Ollama rejected the request…" with an image | Corrupt/empty/unsupported image | Re-capture as a standard PNG/JPG; the error is surfaced immediately (no retries). |
| Vector count keeps growing on re-ingest | (Resolved) ingestion now dedups by source location | Ensure you run a normal `scripts.ingest` (not `--no-prune`) so replaced/pruned work. |
| `No module named scripts.ingest` | Wrong working directory | Run from repo root with `$env:PYTHONPATH = "backend"`. |

**FAQ**

- **Is there a login?** No — the chatbot is anonymous.
- **Does anything go to the cloud?** No — all models and stores are local.
- **How do I add knowledge?** Edit `knowledge_sources.yaml` and run `scripts.ingest` (see the admin guide).
- **Can I change the answer model?** Yes — `ollama pull` it and set `OLLAMA_MODEL`, then restart the backend.
- **Can I change the embedding model?** Yes, but you must re-init Qdrant and re-ingest (see admin guide §8.2).
- **Can I change the assistant's tone or make answers more/less creative?** Yes — set `LLM_SYSTEM_PROMPT_CHAT` and/or `LLM_TEMPERATURE` in `.env` and restart the backend. No re-ingest needed. See admin guide §8.3.
- **Why is the first question slow?** Ollama loads the model into memory on the first call after idle. Keep it resident with `OLLAMA_KEEP_ALIVE` (default `30m`, `-1` = always) and warm up after startup. Measure with `scripts.benchmark_ollama`. See admin guide §8.5.

---

## 10. Glossary

| Term | Meaning |
|------|---------|
| **Chunk** | A small, semantically coherent slice of a document that gets embedded and indexed. |
| **Embedding** | A numeric vector representing text meaning, produced by BGE-M3. |
| **BGE-M3** | The local embedding model (`BAAI/bge-m3`, 1024 dimensions). |
| **Dense retrieval** | Finding chunks by vector similarity in Qdrant. |
| **BM25** | Classic keyword/lexical ranking over chunk text. |
| **RRF** | Reciprocal Rank Fusion — merges dense and lexical result lists. |
| **Qdrant** | The local vector database storing chunk embeddings. |
| **Ollama** | The local runtime serving the chat (`qwen2.5`) and vision (`qwen2.5vl`) models. |
| **Classification** | A metadata label (`Public`/`Internal`/`Confidential`/`Restricted`) stored with content; not an access gate here. |
| **Source locator** | The unique path or URL identifying a document; used to detect changes and prevent duplicates. |
| **Fallback** | The exact message returned when no evidence supports an answer. |

---

## 11. Quick command cheat-sheet

```powershell
# --- one-time backend setup ---
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m playwright install
Copy-Item .env.example .env          # then edit; keep SCHEDULER_ENABLED=false
.\.venv\Scripts\python.exe -m alembic upgrade head

# --- vector store + models ---
cd ..
Copy-Item backend\.env .env          # ingestion runs from the repo root and needs .env here too
$env:PYTHONPATH = "backend"
.\backend\.venv\Scripts\python.exe -m scripts.init_qdrant
ollama pull qwen2.5
ollama pull qwen2.5vl

# --- load knowledge ---
.\backend\.venv\Scripts\python.exe -m scripts.ingest --dry-run
.\backend\.venv\Scripts\python.exe -m scripts.ingest

# --- run the chatbot ---
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
# in another window:
cd frontend
python -m pip install -r requirements.txt
python -m streamlit run streamlit_app.py

# --- verify ---
cd ..
$env:PYTHONPATH = "backend"
.\backend\.venv\Scripts\python.exe -m scripts.smoke_test
```
