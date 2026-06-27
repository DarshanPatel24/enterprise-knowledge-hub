# Knowledge & Ingestion Admin Guide — Enterprise Knowledge Hub

> **Who is this for?** The person who **curates the knowledge** behind the chatbot: deciding which folders and web pages it can answer from, running the ingestion that embeds and indexes them, and choosing/connecting the AI models. It assumes the system is already deployed (see the [Deployment Guide](DEPLOYMENT_GUIDE.md)). No deep coding knowledge is required — every action is spelled out.

> **What "administration" means here.** This product is an **anonymous** chatbot. There are **no users, no roles, no logins, and no admin web page** to manage. "Administration" is entirely about **content**: what the chatbot knows, and how its knowledge stays fresh. You do that by editing one file (`knowledge_sources.yaml`) and running one script (`scripts.ingest`).

---

## 1. Map of administrator tasks

```mermaid
flowchart TD
    A[Knowledge admin] --> B[Declare sources<br/>knowledge_sources.yaml]
    A --> C[Run ingestion<br/>scripts.ingest]
    A --> D[Choose / change AI models<br/>.env + ollama pull]
    A --> E[Schedule refreshes<br/>Windows Task Scheduler]
    A --> F[Verify the stack<br/>scripts.smoke_test]
    A --> G[Handle failures<br/>read ingest log / counts]
```

| Task | Where you do it |
|------|-----------------|
| Add/remove folders and URLs the bot can answer from | Edit `knowledge_sources.yaml` |
| Load or refresh knowledge (embed + index) | `python -m scripts.ingest` |
| Preview what ingestion would change | `python -m scripts.ingest --dry-run` |
| Change which embedding / chat / vision model is used | `backend\.env` + `ollama pull` |
| Keep knowledge fresh automatically | Windows Task Scheduler running `scripts.ingest` |
| Confirm everything is wired up | `python -m scripts.smoke_test` |
| Investigate files that failed to ingest | Read the ingestion summary + log output |

> **One rule to remember:** the chatbot can only answer from content you have **ingested**. Adding a source to the YAML does nothing until you run `scripts.ingest`.

---

## 2. How to run the scripts (read this first)

The helper scripts live in the repo-root `scripts/` folder but import code from `backend/app`. They only run correctly when launched **from the repo root** with the `backend` folder added to Python's path. Open PowerShell and set this up once per window:

```powershell
cd "D:\Octave\AI training\enterprise-knowledge-hub"
$env:PYTHONPATH = "backend"
```

> **The `.env` file must exist at the repo root too.** Settings load relative to
> the folder a process starts from. The API runs inside `backend\` (and reads
> `backend\.env`), but the scripts here run from the **repo root**. If there is
> no `.env` at the root, ingestion silently falls back to built-in defaults
> (e.g. `SQL_SERVER=localhost`, Windows auth) and fails to connect. Copy it once,
> and again whenever you change `backend\.env`:
>
> ```powershell
> Copy-Item backend\.env .env
> ```
>
> Both copies are git-ignored. See [Deployment Guide](DEPLOYMENT_GUIDE.md) §4.4.

Then every command in this guide uses the backend virtual environment's Python:

```powershell
.\backend\.venv\Scripts\python.exe -m scripts.<name> [options]
```

Make sure **SQL Server and Qdrant are running** before ingesting (the [Deployment Guide](DEPLOYMENT_GUIDE.md) covers starting them). Ingestion does **not** need Ollama — answers use Ollama, but embedding uses the local BGE-M3 model.

---

## 3. Declaring knowledge sources (`knowledge_sources.yaml`)

All knowledge is declared in one editable file at the repo root: **`knowledge_sources.yaml`**. It has three parts.

```yaml
# 1) Default classification label applied when a source doesn't set its own.
default_classification: Internal

# 2) Local folders to ingest (scanned recursively).
folders:
  - path: "C:/SharePointSync/IT-Runbooks"
    # classification: Confidential   # optional per-folder override

  - path: "D:/KnowledgeBase/Policies"

# 3) Web pages to ingest (crawled to the given link depth).
urls:
  - url: "https://intranet.example.com/support/docs"
    depth: 1
```

### 3.1 Assigning multiple folder sources (file paths)

Add one entry per folder under `folders:`. Each folder is scanned **recursively**, so every supported file in it and its subfolders is ingested.

```yaml
folders:
  - path: "C:/SharePointSync/IT-Runbooks"
  - path: "D:/KnowledgeBase/Policies"
  - path: "\\\\fileserver\\share\\Product-Docs"   # UNC network path
    classification: Confidential
```

- Use **forward slashes** (`C:/...`) to avoid backslash-escaping problems.
- For network shares, the account running ingestion must have read access to the path.
- An optional per-folder `classification:` overrides `default_classification` for that folder only.

### 3.2 Assigning multiple website sources (URLs)

Add one entry per page under `urls:`. Two fields control how the crawler behaves for each source.

#### `depth` — how many link-hops to follow

`depth` controls how many link-hops the crawler follows from that page.

```yaml
urls:
  - url: "https://intranet.example.com/support/docs"
    depth: 1          # just this page
  - url: "https://docs.example.com/product/guide"
    depth: 2          # this page plus pages it links to, two hops deep
```

- Start with `depth: 1` and increase carefully — each extra hop can multiply the number of pages.
- `depth` is independent of `scope` — you can use any depth with either scope value.

#### `scope` — how far the crawler may wander from the start URL

`scope` limits *which* links the crawler will follow, regardless of depth. Two values are supported:

| Value | Behaviour |
|-------|-----------|
| `domain` | *(default)* Follow any link on the same domain. Suitable for most intranets and product wikis. |
| `document` | Stay inside the document(s) the start page links to. Blocks the portal home, search pages, faceted-filter traps, and links to other publications. Designed for documentation portals (e.g. Fluid Topics) where the start URL is a publication landing page that links to one or more reader documents. |

```yaml
urls:
  # General intranet: follow anything on the same host
  - url: "https://intranet.example.com/support/docs"
    depth: 2
    # scope: domain   ← omit for the default

  # Fluid Topics documentation portal: stay inside the linked documents only
  - url: "https://docs.example.com/p/ProductGuide"
    depth: 10
    scope: document
```

> **When to use `scope: document`:** use it when your start URL is a publication or catalogue page that links out to multiple reader documents, and you only want the content of *those* documents — not search results, the site home page, or other publications. Without it, the crawler follows every link it finds and can pick up hundreds of unrelated pages.

> **How `document` scope works:** it reads the links on the start page (depth 0), records which document families they belong to (by the document identifier in each reader URL), and then only follows pages that belong to those families. If the start page exposes its document links only via JavaScript (no `<a href>` elements), the crawler logs a warning (`crawl_document_scope_no_slugs`) and crawls only the start page — a sign to check the URL in a browser.

- Crawl behavior (timeout, rate limit, max pages, user-agent) is controlled by the `CRAWLER_*` settings in `backend\.env`.
- Treat crawled pages as **untrusted input**: only list URLs you trust.

### 3.3 Classification (what it does — and does not do)

Valid values: `Public`, `Internal`, `Confidential`, `Restricted`.

In this anonymous chatbot, classification is **only a metadata label** stored alongside each chunk (useful for reporting or a future rollout). It does **not** restrict who can see what — there are no users, and every ingested chunk is equally retrievable at chat time. Do not rely on classification to hide content from anyone who can reach the chatbot.

---

## 4. Supported file types

Ingestion processes these extensions; anything else in a folder is ignored:

| Category | Extensions |
|----------|------------|
| Documents | `.pdf`, `.docx`, `.pptx`, `.xlsx`, `.csv` |
| Web/markup | `.html`, `.htm` |
| Images (OCR) | `.png`, `.jpg`, `.jpeg`, `.tiff` |

Image files are run through OCR so any text in them becomes searchable.

---

## 5. How ingestion keeps the index clean

Run ingestion as often as you like — it is **idempotent** and self-correcting. For every source it decides, per file, whether the work is **new**, **replaced**, **skipped**, or **pruned**:

- **New** — a file not seen before is parsed, chunked, embedded, and stored.
- **Replaced** — a file whose contents changed since last time. The old document's vectors and chunks are **deleted first**, then the new version is ingested under the same document. This is why the vector store never bloats on re-ingest.
- **Skipped** — a file that is unchanged (same content) and already indexed; nothing to do.
- **Pruned** — a document whose file no longer exists on disk is removed from SQL and Qdrant (unless you pass `--no-prune`).

Each file is tracked by its **source location** (its path or URL), so editing a file updates that one document instead of creating a duplicate.

---

## 6. Running ingestion

From the repo root with `$env:PYTHONPATH = "backend"` set:

### 6.1 Preview first (no changes)

```powershell
.\backend\.venv\Scripts\python.exe -m scripts.ingest --dry-run
```

The dry run reports exactly what *would* happen without writing anything. Use it whenever you change the YAML.

### 6.2 Run it for real

```powershell
.\backend\.venv\Scripts\python.exe -m scripts.ingest
```

When it finishes it prints a one-line summary:

```
12 new | 3 replaced | 40 skipped | 1 pruned | 2 urls | 0 failed
```

### 6.3 Options

| Command | What it does |
|---------|--------------|
| `... -m scripts.ingest --dry-run` | Preview only; writes nothing. |
| `... -m scripts.ingest` | Full ingest: new + replaced + pruning of deleted files. |
| `... -m scripts.ingest --no-prune` | Ingest new/changed files but **keep** documents whose files were removed. |
| `... -m scripts.ingest --config path\to\other.yaml` | Use a different manifest (e.g. a staging set). |

> The first run on a fresh machine pauses briefly while the BGE-M3 embedding model downloads (~2 GB) into `models/`. Subsequent runs are faster.

---

## 7. Keeping knowledge fresh automatically (Windows Task Scheduler)

Because the chatbot has **no background scheduler** (`SCHEDULER_ENABLED=false`), you decide when ingestion runs. The simplest way to refresh on a schedule is a Windows Scheduled Task.

1. Create a small batch file, e.g. `C:\eknowledge\refresh.cmd`:

   ```bat
   @echo off
   cd /d "D:\Octave\AI training\enterprise-knowledge-hub"
   set PYTHONPATH=backend
   ".\backend\.venv\Scripts\python.exe" -m scripts.ingest >> "C:\eknowledge\ingest.log" 2>&1
   ```

2. Open **Task Scheduler** → **Create Basic Task**.
3. Name it (e.g. "Knowledge Hub ingest"), choose a trigger (e.g. **Daily** at 02:00).
4. Action → **Start a program** → browse to `C:\eknowledge\refresh.cmd`.
5. In the task's properties, tick **Run whether user is logged on or not**, and make sure the account has read access to your source folders and can reach SQL Server and Qdrant.

The log file gives you the same summary line plus any errors for each run.

> Running ingestion does **not** require restarting the backend or frontend. New knowledge is searchable as soon as ingestion finishes.

---

## 8. Connecting and changing the AI models

The product uses **two** Ollama models plus a local embedding model. They are configured in `backend\.env`.

| Role | Setting | Default | Served by |
|------|---------|---------|-----------|
| Embeddings (ingestion + every query) | `EMBEDDING_MODEL` / `EMBEDDING_DIM` | `BAAI/bge-m3` / `1024` | Local (downloaded to `models/`) |
| Chat answers | `OLLAMA_MODEL` | `qwen2.5` | Ollama |
| Reading attached screenshots | `OLLAMA_VISION_MODEL` | `qwen2.5vl` | Ollama |
| Ollama address | `OLLAMA_BASE_URL` | `http://localhost:11434` | — |
| How long a model stays loaded | `OLLAMA_KEEP_ALIVE` | `30m` | Ollama |

### 8.1 Changing the chat or vision model

1. Pull the new model in Ollama, e.g.:

   ```powershell
   ollama pull llama3.1
   ```

2. Update `backend\.env` (`OLLAMA_MODEL=llama3.1` and/or `OLLAMA_VISION_MODEL=...`).
3. Restart the backend so it picks up the change.

No re-ingestion is needed — these models only affect how answers are written, not how content is indexed.

### 8.2 Changing the embedding model (heavier — re-index required)

The embedding model determines the vectors stored in Qdrant. If you change it, the old vectors become incompatible, so you must rebuild the index:

1. Set the new `EMBEDDING_MODEL` and the matching `EMBEDDING_DIM` in `backend\.env` (the dimension **must** match the model — BGE-M3 is 1024).
2. Recreate the Qdrant collection at the new dimension. The simplest reliable path is to delete the existing `enterprise_chunks` collection in Qdrant, then run:

   ```powershell
   .\backend\.venv\Scripts\python.exe -m scripts.init_qdrant
   ```

3. Re-ingest everything:

   ```powershell
   .\backend\.venv\Scripts\python.exe -m scripts.ingest
   ```

4. Restart the backend.

> Mismatched `EMBEDDING_DIM` and collection size cause vector upserts/search to fail. Keep them in lock-step.

### 8.3 Tuning answer style (temperature and system prompt)

You can change *how* answers read — their tone, length tendency, and how factual/creative they are — without changing the model or re-ingesting anything. These are runtime generation settings in `backend\.env`.

1. Open `backend\.env` (and the copy in the repo root if you keep one).
2. Set any of the following, then **restart the backend**:

   ```ini
   # Lower = more factual and repeatable; higher = more varied wording
   LLM_TEMPERATURE=0.1
   # Override the persona/instructions for document-grounded answers (blank = built-in default)
   LLM_SYSTEM_PROMPT_RAG=
   # Override the persona/instructions for conversational answers (blank = built-in default)
   LLM_SYSTEM_PROMPT_CHAT=
   ```

The full set of generation parameters:

| Setting | Default | Safe range | When to change |
|---------|---------|-----------|----------------|
| `LLM_TEMPERATURE` | `0.1` | `0.0`–`0.7` | Raise slightly for more natural phrasing; keep low for strict, factual support answers. |
| `LLM_TOP_P` | `0.9` | `0.5`–`1.0` | Lower to make wording more focused/conservative. |
| `LLM_TOP_K` | `40` | `20`–`100` | Rarely needs changing; lower = more deterministic. |
| `LLM_NUM_PREDICT` | `2048` | `512`–`4096` | Raise if answers get cut off; lower to cap length and latency. |
| `LLM_REPEAT_PENALTY` | `1.1` | `1.0`–`1.3` | Raise if answers repeat themselves. |
| `LLM_SEED` | `-1` | any integer | Set a fixed value for reproducible answers when evaluating quality. |
| `LLM_SYSTEM_PROMPT_RAG` | *(empty)* | — | Customize the assistant's persona/rules for grounded answers. |
| `LLM_SYSTEM_PROMPT_CHAT` | *(empty)* | — | Customize the assistant's persona/rules for conversational answers. |

> **Guardrail:** the mandatory *"if the evidence is absent, say you could not find it"* instruction is always appended automatically and **cannot** be removed via a custom system prompt. This preserves the no-hallucination contract.

No re-ingestion is needed for any of these — they only affect answer generation.

### 8.4 Baking defaults into a custom Ollama model (optional)

If you want your tuned system prompt and parameters to live inside a named Ollama model (instead of `.env`), you can generate an Ollama `Modelfile` from the current settings:

1. Generate the Modelfile from your current configuration:

   ```powershell
   .\backend\.venv\Scripts\python.exe -m scripts.create_modelfile
   ```

2. Build the model in Ollama using the printed command, e.g.:

   ```powershell
   ollama create enterprise-assistant -f Modelfile
   ```

3. Point the app at it (`OLLAMA_MODEL=enterprise-assistant` in `backend\.env`) and restart the backend.

The runtime `.env` settings still apply on top of the baked model, so you can keep iterating without rebuilding. This step is optional — the `.env` approach in §8.3 is sufficient for most deployments.

### 8.5 Speeding up responses (latency)

The biggest cause of a slow reply is **Ollama loading a model into memory**. The
first question after the backend (or Ollama) has been idle pays the full load
cost — a few seconds for the chat model, longer for the larger vision model.
Alternating between text and image questions can also force a reload if both
models do not fit in memory at once.

Levers, in order of impact:

| Lever | Where | Effect |
|-------|-------|--------|
| `OLLAMA_KEEP_ALIVE` | `backend\.env` | How long a model stays resident after a request. Default `30m`; set `-1` to keep it loaded indefinitely. Higher = fewer reloads, more memory held. |
| Warm-up request | After startup | Ask one throwaway question (and attach a small image once) so both models load before real users arrive. |
| `OLLAMA_MAX_LOADED_MODELS=2` | Ollama **server** environment | Lets the chat and vision models stay resident together, avoiding reloads when users switch between text and screenshots. Needs enough RAM/VRAM. |
| GPU offload | Ollama host | A supported GPU is the single largest speed-up for generation. |
| `LLM_NUM_PREDICT` | `backend\.env` (§8.3) | Lowering the max output tokens caps worst-case length and tail latency. |

To measure real latency on your hardware (it separates the one-off model-load
cost from steady-state speed), run the benchmark from the repo root:

```powershell
$env:PYTHONPATH = "backend"
.\backend\.venv\Scripts\python.exe -m scripts.benchmark_ollama          # chat model
.\backend\.venv\Scripts\python.exe -m scripts.benchmark_ollama --vision # add the image path
```

> **Invalid images fail fast.** If an attached image is corrupt or unsupported,
> Ollama rejects it and the chatbot now surfaces a clear *"Ollama rejected the
> request…"* message immediately instead of retrying. Re-take the screenshot as
> a standard PNG/JPG and try again.

---

## 9. Verifying the stack

After deployment or any model change, confirm everything is healthy:

```powershell
.\backend\.venv\Scripts\python.exe -m scripts.smoke_test
```

It checks, in one pass: SQL Server connectivity, Qdrant connectivity (and whether the collection exists), the Ollama **chat** model (`qwen2.5`), the Ollama **vision** model (`qwen2.5vl`), and a BGE-M3 embedding (verifying the 1024-dim output). A healthy stack prints `5/5 checks passed`.

You can also check the backend directly:

- `http://localhost:8000/health` — liveness (API process is up).
- `http://localhost:8000/api/v1/health/detail` — readiness (SQL Server + Qdrant reachable).

---

## 10. Monitoring ingestion and handling failures

- **The summary line** is your first signal. A non-zero `failed` count means some files or URLs could not be processed.
- **The log output** (or your scheduled-task log file) names each problem file/URL and the reason.

Common causes and fixes:

| Symptom | Likely cause | Fix |
|---------|--------------|-----|
| `failed` count > 0 for a document | Corrupt file, password-protected PDF, or unsupported content | Open/repair the file; remove it from the source folder if it cannot be parsed. |
| A URL fails to ingest | Page did not load within the timeout, or blocked the crawler | Lower `depth`; confirm the URL loads in a browser; adjust `CRAWLER_TIMEOUT_MS`. |
| Crawl visits irrelevant pages or wanders into other publications / search / the site home | Default `domain` scope follows all same-domain links, including portal home, search, and unrelated publications | Add `scope: document` to that URL entry in `knowledge_sources.yaml` (§3.2). The crawler will stay inside the documents the start page links to and block search, home, and other publications. |
| Everything `skipped`, nothing new | Files unchanged since last run | Expected — edit a file or add a source to see changes. |
| Counts look right but chat says "could not find" | Question doesn't match ingested content, or backend not restarted after first ingest | Confirm the relevant source is in the YAML and ingested; rephrase the question. |
| First question after idle is slow | Ollama is loading the model into memory | Expected on the first call; keep models resident with `OLLAMA_KEEP_ALIVE` and send a warm-up question after startup (§8.5). |
| Chat shows "Ollama rejected the request…" after attaching an image | The image is corrupt, empty, or an unsupported format | Re-capture the screenshot as a standard PNG/JPG and resend; the error now appears immediately without retries (§8.5). |
| `init_qdrant`/`ingest` cannot reach Qdrant | Qdrant not running | Start Qdrant, then re-run. |

Persistent processing failures are also recorded internally as **failed events** (a dead-letter log) for later inspection by operators; see [docs/OPERATIONS.md](docs/OPERATIONS.md).

---

## 11. Common scenarios

- **Add a new knowledge area.** Add the folder/URL to `knowledge_sources.yaml` → `--dry-run` → `scripts.ingest`.
- **Remove a knowledge area.** Delete its entry from the YAML and (for folders) the files from disk, then run `scripts.ingest` so pruning removes the stale documents. If you only removed the YAML entry but kept the files, use a full ingest without `--no-prune` after deleting the files, or remove the documents in a controlled cleanup.
- **Refresh after editing documents.** Just re-run `scripts.ingest`; changed files are detected and replaced.
- **Move to a better answer model.** `ollama pull` the new model, update `OLLAMA_MODEL`, restart the backend (§8.1).
- **Make answers more factual or change the tone.** Adjust `LLM_TEMPERATURE` and/or `LLM_SYSTEM_PROMPT_CHAT`, then restart the backend (§8.3). No re-ingest needed.
- **Make responses faster.** Keep models resident with `OLLAMA_KEEP_ALIVE`, warm up after startup, and (if RAM allows) set `OLLAMA_MAX_LOADED_MODELS=2` on the Ollama server (§8.5).
- **Switch embedding model.** Follow the full re-index procedure (§8.2).

---

## 12. Where to go next

- People asking questions: [Chat User Guide](USER_GUIDE.md).
- Full reference (API, settings, FAQ, glossary): [Help Guide](HELP_GUIDE.md).
- Install from scratch: [Deployment Guide](DEPLOYMENT_GUIDE.md).
- Operations and reliability details: [docs/OPERATIONS.md](docs/OPERATIONS.md).
