# Deployment Guide — Enterprise Knowledge Hub

> **Who is this for?** Anyone who needs to install and run the Enterprise Knowledge Hub on a **Windows** computer **from scratch**, even with zero prior experience. Every step is spelled out. Do not skip any step. Do them in order, top to bottom.

> **What you are building.** A fully local ("local-first") technical-support chatbot. Nothing leaves your machine. Anyone can open it in a browser and ask questions — **there is no login and no user accounts**. The answers are grounded in your own enterprise documents. It has two halves:
>
> 1. **The chat application** — what people use every day.
> 2. **Offline ingestion** — a script you run yourself (now and whenever your documents change) that reads your files and web pages, turns them into searchable "embeddings", and stores them so the chatbot can find them.
>
> Five programs run on your own computer:
>
> | Part | What it does | Where it listens |
> |------|--------------|------------------|
> | **SQL Server** | The "source of truth" database | (SQL Server default port) |
> | **Qdrant** | Vector search engine | `http://localhost:6333` |
> | **Ollama** | Local AI model runtime (chat + vision models) | `http://localhost:11434` |
> | **Backend (FastAPI)** | The brain / chat API | `http://localhost:8000` |
> | **Frontend (Streamlit)** | The chat website you click on | `http://localhost:8501` |
>
> Two AI models do the heavy lifting, and they are **deliberately separate**:
>
> | Model | Role | Served by |
> |-------|------|-----------|
> | **BGE-M3** (`BAAI/bge-m3`) | Turns text into embeddings (used during ingestion **and** for every question) | Local, downloaded to `models/` |
> | **Qwen 2.5** (`qwen2.5`) | Writes the chat answers | Ollama |
> | **Qwen 2.5 VL** (`qwen2.5vl`) | Understands attached screenshots/images | Ollama |

---

## 0. The big picture (read this first)

```mermaid
flowchart LR
    subgraph Ingestion["Offline ingestion (you run this script)"]
        SRC[Your folders + URLs<br/>knowledge_sources.yaml] --> ING[scripts.ingest]
        ING --> EMB[BGE-M3<br/>embeddings on disk]
    end
    ING --> SQL[(SQL Server<br/>system of record)]
    ING --> QD[(Qdrant<br/>vector store :6333)]
    User([Anyone in a browser]) -->|asks a question| FE[Frontend<br/>Streamlit :8501]
    FE -->|HTTP requests| BE[Backend<br/>FastAPI :8000]
    BE --> SQL
    BE --> QD
    BE --> OL[Ollama<br/>qwen2.5 + qwen2.5vl :11434]
```

You will install the supporting services first (SQL Server, Qdrant, Ollama), then the backend, then load your knowledge into the system with the ingestion script, then start the chat website and verify it works.

**Rough order of the whole guide:**

1. Install prerequisites (Python, Git, ODBC driver, SQL Server, Qdrant, Ollama).
2. Get the source code.
3. Create the database.
4. Set up the backend (virtual environment + dependencies + configuration).
5. Create the database tables (migrations).
6. Initialize the vector store (the Qdrant collection).
7. Download the two AI models.
8. Tell the system where your knowledge lives (`knowledge_sources.yaml`).
9. Run ingestion (embed your documents and store them).
10. Start the chat service (backend + frontend).
11. Verify everything is healthy.

> **No administrator, no user accounts, no scheduled crawling.** The chatbot is anonymous. Ingestion happens only when *you* run the script in step 9 (you can automate that later — see the [Knowledge & Ingestion Admin Guide](ADMIN_GUIDE.md)).

---

## 0.1 The easy path: the guided `deploy.ps1` script

> **Recommended for most people.** Steps 2–11 below are fully automated by a single guided PowerShell script at the repo root: `deploy.ps1`. It checks your prerequisites, creates the virtual environment, installs everything, walks you through editing `.env` (and validates the SQL connection for you), runs the migrations, initialises Qdrant, pulls the AI models, validates your `knowledge_sources.yaml`, runs ingestion, and starts all the services — pausing to ask for confirmation wherever a human decision is needed. **You still must install the prerequisites in step 1 yourself** (the script detects them and tells you what is missing, but does not install machine-level software).

From the repo root, in a PowerShell window:

```powershell
# Full first-time (and re-runnable) guided setup — walks Steps 2-11 in order.
.\deploy.ps1

# Or run a specific phase directly:
.\deploy.ps1 -Start     # start the 5 services for daily use (Step 10)
.\deploy.ps1 -Stop      # stop the services this tool started
.\deploy.ps1 -Ingest    # refresh the knowledge base (dry-run -> confirm -> ingest) (Step 9)
.\deploy.ps1 -Verify    # smoke test + backend health check (Step 11)
```

For everyday operations there are also four thin wrapper scripts at the repo root (each just calls `deploy.ps1`, so there is one source of truth):

| Wrapper | What it does |
|---------|--------------|
| `.\start-stack.ps1` (add `-Stop` to stop) | Start (or stop) all five services. |
| `.\run-ingestion.ps1` | Run ingestion now, unattended and logged. `-Test` = dry-run only; `-Register [-At 02:00]` = create a daily Windows Task Scheduler job; `-Unregister` removes it. |
| `.\health-check.ps1` | Stack smoke test + backend health check. |
| `.\serve-webui.ps1` (add `-Stop` to stop) | Start the stack and print the shareable `http://<HOSTNAME>:8501` URL for colleagues (see §14). |

What the script handles for you:

| Manual step below | Automated by |
|-------------------|--------------|
| 3. Create the database | `deploy.ps1` (via `scripts/ensure_db.py` — idempotent; safe if the DB already exists) |
| 4. Backend (venv, dependencies, `.env`, data folders) | `deploy.ps1` (with guided `.env` editing + SQL validation) |
| 5. Migrations | `deploy.ps1` |
| 6. Initialize Qdrant collection | `deploy.ps1` (offers to start Qdrant if it is not running) |
| 7. Download AI models | `deploy.ps1` (confirms before the multi-GB downloads) |
| 8–9. Knowledge sources + ingestion | `deploy.ps1` / `deploy.ps1 -Ingest` (dry-run validation first) |
| 10. Start the services | `deploy.ps1 -Start` (each in its own window) |
| 11. Verify / health | `deploy.ps1 -Verify` (smoke test + health endpoint) |

Unlike a typical installer, the script does **not** skip steps it thinks are already done — it walks **every** step on each run (the underlying operations are safe to re-run: an existing venv is reused, and migrations, the Qdrant collection, and model pulls are all idempotent). It echoes each command before running it and streams the real output, so what you see matches doing the guide by hand. It keeps the two `.env` copies (`backend\.env` and the repo-root `.env`) in sync automatically.

> **Tips.**
> - If your Qdrant executable is not at `C:\qdrant\qdrant.exe`, set `$env:EKH_QDRANT_EXE` to its full path before running.
> - If PowerShell blocks the script, run once: `Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned`.
> - Prefer to do it by hand, or hit a problem? The full manual procedure below is the source of truth and always works.

---

## 1. Install the prerequisites

You only do this section **once** per machine. If something is already installed, skip that item.

### 1.1 Python 3.11 or newer

1. Go to the official Python downloads page — **https://www.python.org/downloads/** — and download **Python 3.11** (or newer) for Windows.
2. Run the installer.
3. **VERY IMPORTANT:** on the first screen, tick the checkbox **"Add python.exe to PATH"** before clicking Install. If you forget this, later commands will not find Python.
4. Verify: open **PowerShell** (press the Windows key, type `PowerShell`, press Enter) and run:

   ```powershell
   python --version
   ```

   You should see something like `Python 3.11.x`. If you see an error, reinstall and make sure you ticked "Add to PATH".

### 1.2 Git (to download the code)

1. Download **Git for Windows** from **https://git-scm.com/download/win** and install it with the default options.
2. Verify:

   ```powershell
   git --version
   ```

   > If you already have the project folder on disk, you can skip Git entirely.

### 1.3 Microsoft ODBC Driver 18 for SQL Server

This is the piece that lets Python talk to SQL Server.

1. Download **ODBC Driver 18 for SQL Server** from Microsoft's official page: **https://learn.microsoft.com/sql/connect/odbc/download-odbc-driver-for-sql-server**.
2. Run the installer and accept the defaults.
3. This driver name must match exactly what the app expects: `ODBC Driver 18 for SQL Server`. (It already matches the default configuration — you do not need to change anything.)

### 1.4 Microsoft SQL Server

You need a running SQL Server instance. The easiest free option is **SQL Server Express** or **SQL Server Developer Edition**.

1. Download **SQL Server Developer** or **Express** edition from Microsoft: **https://www.microsoft.com/en-us/sql-server/sql-server-downloads**.
2. Run the installer and choose the **Basic** installation type.
3. When it finishes, note the **server name** it gives you. For a default local install this is usually `localhost` (sometimes `localhost\SQLEXPRESS` for Express edition).
4. (Recommended) Also install **SQL Server Management Studio (SSMS)** — a free graphical tool to run SQL commands — from **https://learn.microsoft.com/sql/ssms/download-sql-server-management-studio-ssms**. We will use it to create the database in step 3.
5. This guide uses **Windows authentication** (also called "trusted connection"), which means SQL Server trusts the Windows account you are logged in with. No SQL password is needed. This is already the default in the app configuration.

   > If your server name is **not** `localhost` (for example `localhost\SQLEXPRESS`), write it down — you will put it into the configuration file in step 4.4.

### 1.5 Qdrant (vector search engine)

Qdrant stores the mathematical "fingerprints" of your documents so the app can find similar text fast.

1. Open the latest Qdrant release page in your browser: **https://github.com/qdrant/qdrant/releases/latest**
2. Scroll down to the **Assets** section and click the Windows file named **`qdrant-x86_64-pc-windows-msvc.zip`** to download it. (This is the only Windows download; the other assets are for Linux, macOS, or Docker. There is no standalone `qdrant.exe` to download — it lives inside this ZIP.)
3. Create a folder named `C:\qdrant`.
4. Open the downloaded ZIP (in File Explorer, right-click it and choose **Extract All**), then copy the `qdrant.exe` file from inside it into `C:\qdrant`. When you are done you should have the file `C:\qdrant\qdrant.exe`.
5. That's all for now — confirm `C:\qdrant\qdrant.exe` exists. You will start it later in step 10.2, and the first time it runs it will create a `storage` subfolder next to it where the vectors are kept.

   > Alternative: if you have Docker Desktop you could instead run Qdrant in a container (`docker run -p 6333:6333 qdrant/qdrant`), but this guide assumes the plain Windows binary above so no extra tools are required.

### 1.6 Ollama (local AI model runtime)

1. Go to **https://ollama.com/download** and download **Ollama for Windows**.
2. Run the installer (defaults are fine).
3. Verify:

   ```powershell
   ollama --version
   ```

We download the actual AI models later in step 7 (they are large files, so we do it once everything else is ready).

---

## 2. Get the source code

Pick a folder where you want the project to live, for example `C:\Apps`.

```powershell
cd "C:\Apps"
git clone <REPOSITORY_URL> enterprise-knowledge-hub
cd enterprise-knowledge-hub
```

> Replace `<REPOSITORY_URL>` with the actual repository address. If you already have the `enterprise-knowledge-hub` folder, just `cd` into it and skip the clone.

> **Path placeholder — read this once.** From here on, this guide writes the repo root as `C:\path\to\enterprise-knowledge-hub`. That is a **placeholder you must replace** with the real folder where you cloned the project (for example `C:\Apps\enterprise-knowledge-hub`). Whenever you see `C:\path\to\enterprise-knowledge-hub` in a command, substitute your own path. If you use the guided `deploy.ps1` (§0.1) you never type these paths at all — it detects them automatically.

From now on, **"the repo root"** means this `enterprise-knowledge-hub` folder. Many commands below depend on which folder you are in, so pay attention to the `cd` lines.

The important files and folders inside the repo root:

```
enterprise-knowledge-hub/
├─ backend/                 ← the chat API (Python/FastAPI)
├─ frontend/                ← the chat website (Python/Streamlit)
├─ scripts/                 ← setup + ingestion helpers (init Qdrant, ingest, smoke test, SQL schema)
├─ knowledge_sources.yaml   ← YOU edit this to list your folders and URLs
├─ data/                    ← working files live here
├─ docs/                    ← deeper technical docs
└─ README.md
```

---

## 3. Create the database

> **Using `deploy.ps1`? This step is automatic.** `deploy.ps1` runs `scripts/ensure_db.py` which creates the `EnterpriseKnowledgeHub` database automatically (idempotent — re-running it when the database already exists is safe). If you are following the guided script, skip the SSMS steps below and continue from step 4. Only follow the manual steps here if you are **not** using `deploy.ps1` or need to create the database with a different tool.

1. Open **SQL Server Management Studio (SSMS)** and connect to your server (server name from step 1.4, authentication = **Windows Authentication**).
2. Click **New Query** and run:

   ```sql
   IF DB_ID('EnterpriseKnowledgeHub') IS NULL
       CREATE DATABASE EnterpriseKnowledgeHub;
   ```

3. That is all you need for now — an empty database named `EnterpriseKnowledgeHub`. The **tables** are created automatically in step 5.

   > Do not have SSMS? You can also create the database from the command line using `sqlcmd`, but SSMS is the simplest for beginners.

---

## 4. Set up the backend

All commands in this section assume you start from the **repo root**.

### 4.1 Create a Python virtual environment

A "virtual environment" is a private, isolated copy of Python just for this project, so it does not interfere with other Python software on your machine.

```powershell
cd backend
python -m venv .venv
```

This creates a `.venv` folder inside `backend/`.

### 4.2 Activate the virtual environment

```powershell
.\.venv\Scripts\Activate.ps1
```

After this, your PowerShell prompt should start with `(.venv)`. That means the environment is active.

> **If you get a red error about "running scripts is disabled on this system":** Windows is blocking the activation script. Fix it by running this once, then try activating again:
>
> ```powershell
> Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
> ```
>
> Alternatively, you can skip activation entirely and call Python directly using its full path: `.\.venv\Scripts\python.exe` instead of `python`. This guide shows both styles.

### 4.3 Install the backend dependencies

```powershell
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

This downloads all the Python libraries the backend needs (FastAPI, SQLAlchemy, Qdrant client, the embeddings library, etc.). It can take several minutes the first time.

Then install the browser engine used by the web crawler:

```powershell
python -m playwright install
```

### 4.4 Create your configuration file (`.env`)

The backend reads its settings from a file named `.env`. A template is provided.

1. Still inside the `backend` folder, copy the template:

   ```powershell
   Copy-Item .env.example .env
   ```

   > **The `.env` must exist in two places.** Settings are loaded **relative to the folder a process is started from**. The API server starts inside `backend\` and reads `backend\.env`, but the ingestion script (`scripts.ingest`, step 9) starts from the **repo root** and reads a `.env` there. You will edit `backend\.env` next (step 2), then copy it to the repo root in **step 3** so both locations match. Both copies are git-ignored.

2. Open `backend\.env` in a text editor (Notepad works) and review these key settings:

   | Setting | Default | When to change it |
   |---------|---------|-------------------|
   | `SQL_SERVER` | `localhost` | Change to match your SQL Server. See the **server name formats** below for named instances and TCP ports. |
   | `SQL_DATABASE` | `EnterpriseKnowledgeHub` | Keep, unless you named the database differently in step 3. |
   | `SQL_DRIVER` | `ODBC Driver 18 for SQL Server` | Keep (matches step 1.3). |
   | `SQL_TRUSTED_CONNECTION` | `yes` | Keep `yes` for **Windows authentication**. Set to `no` to use **SQL Server authentication** (then fill in `SQL_USER` and `SQL_PASSWORD` below). |
   | `SQL_USER` | *(empty)* | Only used when `SQL_TRUSTED_CONNECTION=no`. The SQL login name (e.g. `sa` or a dedicated app login). |
   | `SQL_PASSWORD` | *(empty)* | Only used when `SQL_TRUSTED_CONNECTION=no`. The SQL login's password. Keep this file private; never commit it. |
   | `QDRANT_HOST` / `QDRANT_PORT` | `localhost` / `6333` | Keep. |
   | `QDRANT_COLLECTION` | `enterprise_chunks` | Keep (the vector collection name). |
   | `OLLAMA_BASE_URL` | `http://localhost:11434` | Keep. |
   | `OLLAMA_MODEL` | `qwen2.5` | The **chat** model (writes answers). Keep (matches step 7). |
   | `OLLAMA_VISION_MODEL` | `qwen2.5vl` | The **vision** model (reads attached screenshots). Keep (matches step 7). |
   | `OLLAMA_KEEP_ALIVE` | `30m` | How long Ollama keeps a model loaded after a request (`-1` = keep loaded indefinitely). Higher values avoid slow model reloads between questions. See [Admin Guide](ADMIN_GUIDE.md) §8.5. |
   | `LLM_TEMPERATURE` | `0.1` | Keep. Lower = more factual/repeatable answers. One of several `LLM_*` generation settings. |
   | `LLM_*` (system prompt & sampling) | *(tuned defaults)* | **Advanced.** The `LLM_SYSTEM_PROMPT_*` and other `LLM_*` sampling settings control answer persona and style. Defaults are tuned for grounded RAG — leave as-is unless tuning. See [Admin Guide](ADMIN_GUIDE.md) §8.3. |
   | `EMBEDDING_MODEL` | `BAAI/bge-m3` | The **embedding** model. Keep. If you change it, you must also change `EMBEDDING_DIM`, re-initialize Qdrant, and re-ingest everything. |
   | `EMBEDDING_DIM` | `1024` | Keep (must match the embedding model; BGE-M3 = 1024). |
   | `CORS_ALLOW_ORIGINS` | `http://localhost:8501` | Keep (this is the frontend's address). |
   | `SCHEDULER_ENABLED` | `false` | Keep **`false`**. The chatbot does not need background jobs; ingestion is something you run yourself (step 9). |

   For a standard local install, the **defaults work as-is** and you only need to touch `SQL_SERVER` if your server name differs.

   #### `SQL_SERVER` name formats (important for ODBC)

   This value is passed to the **ODBC driver**, which uses different syntax than the `sqlcmd` tool. A common mistake is copying a `sqlcmd` connection string (with a `tcp:` prefix) into `.env` — ODBC cannot parse it and silently falls back to **Named Pipes**, producing a confusing `08001 Named Pipes Provider` error even though the server is reachable.

   | Your setup | Correct `SQL_SERVER` value | Notes |
   |------------|----------------------------|-------|
   | Default instance, default port | `localhost` | Simplest case. |
   | Default instance, explicit TCP port | `localhost,1433` | Comma before the port. **No** `tcp:` prefix. |
   | Named instance (recommended) | `localhost\MSSQLSERVER2022` | Backslash before the instance name, **no port**. SQL Browser resolves the instance's (possibly dynamic) port automatically. |
   | Named instance on a *known static* TCP port | `localhost,1433` | If you configured a fixed port, connect by `host,port` and omit the instance name. Avoid mixing `\instance` **and** `,port` — that combination often fails. |

   > **Do NOT use a `tcp:` prefix in `.env`.** `tcp:localhost,1433` works in `sqlcmd` but is invalid for ODBC. For a named instance, prefer the instance form `localhost\MSSQLSERVER2022` (no port). If a direct `sqlcmd -S tcp:localhost,1433 ...` succeeds but the backend health check still reports SQL Server unhealthy with a Named Pipes error, the `tcp:` prefix is the cause; if it reports a *TCP Provider ... actively refused* error, you are pointing at a port nothing is listening on — use the instance name instead.

   > **Restart fully after editing `.env`.** The backend caches settings on startup. After changing `SQL_SERVER` (or any value), stop the API process completely (`Ctrl+C`, or `Stop-Process -Name python -Force`) and start it again — a live `--reload` does not always reload environment values.

   > **Keep both `.env` copies in sync.** If you edit `backend\.env`, copy it to the repo root again (`Copy-Item backend\.env .env`). The API reads `backend\.env`; ingestion reads the root `.env`.

   > **Set `SCHEDULER_ENABLED=false`.** The shipped `.env.example` may still say `true` (a leftover from the older platform). This chatbot does not run scheduled crawling or folder monitoring, so leave the scheduler off.

   > **Never commit your real `.env` file to source control.** It is for your machine only.

3. **Copy the finished `.env` to the repo root.** The offline ingestion script (`scripts.ingest`, step 9) runs from the **repo root** and loads its settings from a `.env` there — not from `backend\.env`. From inside `backend`, copy it up one level:

   ```powershell
   Copy-Item .env ..\.env
   ```

   Repeat this copy **every time you edit `backend\.env`** so the two stay in sync. Without a root `.env`, ingestion silently falls back to built-in defaults (`SQL_SERVER=localhost`, Windows auth) and fails to connect with a `Named Pipes Provider ... localhost` error. Both copies are git-ignored.

### 4.5 Create the data folders

The app stores uploaded files and downloaded AI models on disk. Create those folders (from the repo root):

```powershell
cd ..
New-Item -ItemType Directory -Force -Path .\data\uploads | Out-Null
New-Item -ItemType Directory -Force -Path .\models | Out-Null
```

---

## 5. Create the database tables (migrations)

The app uses **Alembic** to create and update database tables. The migration files already ship with the repo, so you only need to **apply** them — you do **not** generate any. Run from the **`backend`** folder with the virtual environment active.

```powershell
cd backend
.\.venv\Scripts\Activate.ps1   # if not already active
```

1. Apply all migrations to create the tables in SQL Server:

   ```powershell
   .\.venv\Scripts\python.exe -m alembic upgrade head
   ```

   You should see it run `0001_initial_schema` and then `0002_add_failed_events`. When it finishes without errors, your `EnterpriseKnowledgeHub` database now contains all the required tables (documents, chunks, failed events, etc.).

2. (Optional) Confirm the database is at the latest migration:

   ```powershell
   .\.venv\Scripts\python.exe -m alembic current
   ```

   It should report `0002_add_failed_events (head)`.

> **Do NOT run `alembic revision --autogenerate`.** That command is only for developers who change the ORM models to create a *new* migration, and it requires the database to already be at `head`. Running it on a fresh database fails with `Target database is not up to date`. For deploying, `upgrade head` is the only command you need.

> **Prefer raw SQL instead?** The repo also ships a plain SQL script that creates every table: `scripts/setup_db.sql`. You can open it in SSMS and run it against the `EnterpriseKnowledgeHub` database as an alternative to Alembic. The Alembic path above is the recommended one because it keeps future schema changes in sync.

> **If `alembic upgrade` fails with `Login failed for user '...'`:** the app fell back to Windows authentication because credentials are missing or `.env` was not created. Confirm `backend\.env` exists (step 4.4) and, if you use **SQL Server authentication**, that `SQL_TRUSTED_CONNECTION=no` with valid `SQL_USER`/`SQL_PASSWORD`. The SQL login must exist on the server (Mixed Mode auth enabled) and have access to the database.

> **If `alembic upgrade` fails to connect at all:** double-check `SQL_SERVER` in your `.env`, that SQL Server is running (open the **Services** app and look for "SQL Server"), and that the database from step 3 exists.

---

## 6. Initialize the vector store (the Qdrant collection)

The chatbot stores the mathematical "fingerprints" of your documents in a Qdrant **collection** called `enterprise_chunks`. Create it once with the helper script.

> **IMPORTANT — Qdrant must be running first.** This script connects to Qdrant on `localhost:6333`. If Qdrant is not running you will get `[WinError 10061] No connection could be made because the target machine actively refused it`. Start Qdrant in a **separate PowerShell window** and leave it running:
>
> ```powershell
> C:\qdrant\qdrant.exe
> ```
>
> Wait until it prints that it is listening on `6333`. Confirm it is reachable (in any window):
>
> ```powershell
> curl http://localhost:6333/
> ```
>
> You should get a small JSON/text response. If you get a connection error instead, Qdrant did not start or crashed — check its window for errors before continuing.

> **IMPORTANT — how to run the scripts correctly.** The scripts live in the repo-root `scripts/` folder, but they import code from `backend/app`. They only run correctly when you launch them **from the repo root** with the `backend` folder added to Python's path. Use exactly the pattern below.

1. With Qdrant running (above), open a **new** PowerShell window at the **repo root** and point Python at the backend code:

   ```powershell
   cd "C:\path\to\enterprise-knowledge-hub"
   $env:PYTHONPATH = "backend"
   ```

2. Create the collection:

   ```powershell
   .\backend\.venv\Scripts\python.exe -m scripts.init_qdrant
   ```

   This creates the `enterprise_chunks` collection (vector size 1024, cosine distance) and the payload indexes the retrieval engine needs. It is **idempotent** — running it again is safe and will not duplicate anything.

> The repo also ships legacy seed scripts (`seed_roles`, `seed_admin`, `seed_websites`) from the older multi-user platform. **You do not need them** for this anonymous chatbot — skip them.

---

## 7. Download the two AI models

This product uses **two** Ollama models on purpose (see the table in the intro): one writes the answers, one reads attached screenshots. Pull both once:

```powershell
ollama pull qwen2.5
ollama pull qwen2.5vl
```

- `qwen2.5` is the **chat** model and must match `OLLAMA_MODEL` in your `.env`.
- `qwen2.5vl` is the **vision** model and must match `OLLAMA_VISION_MODEL` in your `.env`.

These downloads are several gigabytes each, so they can take a while the first time.

> The **embeddings** model (`BAAI/bge-m3`) is not pulled through Ollama. It downloads automatically (about 2 GB) the first time you run ingestion or ask a question, and is cached into the `models/` folder. The very first run after a fresh install may pause for a minute while this happens — that is normal.

---

## 8. Tell the system where your knowledge lives (`knowledge_sources.yaml`)

The chatbot can only answer from documents you have ingested. You declare those sources in one editable file at the repo root: **`knowledge_sources.yaml`**. Open it in a text editor.

### ⚠️ Important: Windows Paths in YAML

In YAML, backslashes (`\`) inside double quotes are **escape characters**. If you use Windows paths with backslashes, the YAML parser will fail with `ScannerError: found unknown escape character`.

**Choose one of these three styles for your folder paths:**

**Option 1 — Forward slashes (recommended, works on Windows):**
```yaml
folders:
  - path: "C:/path/to/your/documents"
```

**Option 2 — Single quotes (preserves backslashes literally):**
```yaml
folders:
  - path: 'C:\path\to\your\documents'
```

**Option 3 — Double backslashes (escape each backslash):**
```yaml
folders:
  - path: "C:\\path\\to\\your\\documents"
```

All three are valid. For consistency with the examples below, we use **forward slashes**, but pick whichever you find clearest.

---

```yaml
# The classification label applied to content when a source does not set its own.
default_classification: Internal

# Local folders to ingest. Each folder is scanned recursively.
folders:
  - path: "C:/SharePointSync/IT-Runbooks"
    # classification: Confidential   # optional per-folder override

  - path: "D:/KnowledgeBase/Policies"

# Web pages to ingest. Each URL is crawled up to the given link depth.
urls:
  - url: "https://intranet.example.com/support/docs"
    depth: 1
```

**How to assign multiple sources:**

- **Folders (file paths):** add one `- path: "..."` entry per folder under `folders:`. Use forward slashes (`C:/...`) to avoid backslash escaping. Every supported file inside the folder (and its subfolders) is ingested. Supported file types:

  `.pdf`, `.docx`, `.pptx`, `.xlsx`, `.csv`, `.html`, `.htm`, `.png`, `.jpg`, `.jpeg`, `.tiff`

- **Web pages (URLs):** add one `- url: "..."` entry per page under `urls:`. `depth: 1` ingests just that page; a higher depth follows links that many hops deep (stay small to start).

- **Classification (optional):** `default_classification` labels everything unless a folder sets its own `classification:`. Valid values are `Public`, `Internal`, `Confidential`, `Restricted`. In this anonymous chatbot, classification is just a **metadata label stored with each chunk** — it does **not** gate who can see what (there are no users).

> Tip: start with **one small folder** so your first ingestion is quick, then add more sources and re-run.

---

## 9. Run ingestion (embed your documents and store them)

This is the step that reads your sources, splits them into chunks, creates embeddings with **BGE-M3**, and writes them into SQL Server + Qdrant. Run it now, and re-run it whenever your documents change.

You still need the repo-root PowerShell with `$env:PYTHONPATH = "backend"` from step 6. Make sure **SQL Server and Qdrant are running**.

> **Ingestion reads the root `.env`, not `backend\.env`.** Because you run this command from the repo root, settings are loaded from a `.env` in the repo root. If you have not copied it there yet (step 4.4), do it now — otherwise ingestion falls back to defaults and fails with a `Named Pipes Provider ... Could not open a connection to ... localhost` error:
>
> ```powershell
> Copy-Item backend\.env .env
> ```

1. **Preview first (no changes written).** A dry run shows you exactly what would be ingested, replaced, or pruned:

   ```powershell
   .\backend\.venv\Scripts\python.exe -m scripts.ingest --dry-run
   ```

2. **Run it for real:**

   ```powershell
   .\backend\.venv\Scripts\python.exe -m scripts.ingest
   ```

   When it finishes it prints a summary like:

   ```
   12 new | 0 replaced | 0 skipped | 0 pruned | 1 urls | 0 failed
   ```

   - **new** — files ingested for the first time.
   - **replaced** — files that changed since last time (the old version is removed and re-ingested, so nothing piles up).
   - **skipped** — unchanged files (nothing to do).
   - **pruned** — documents removed because the file no longer exists on disk.
   - **urls** — web pages crawled and ingested.
   - **failed** — files that could not be processed (check the log output).

**Useful options:**

| Command | What it does |
|---------|--------------|
| `... -m scripts.ingest --dry-run` | Preview only; writes nothing. |
| `... -m scripts.ingest` | Full ingest with replace-on-change **and** pruning of deleted files. |
| `... -m scripts.ingest --no-prune` | Ingest new/changed files but **keep** documents whose files were removed. |
| `... -m scripts.ingest --config path\to\other.yaml` | Use a different manifest file. |

> The first real run will pause briefly while BGE-M3 downloads (see step 7). After that, ingestion is the only thing you re-run when your knowledge changes — the chat service does not need restarting. For automating this on a schedule, see the [Knowledge & Ingestion Admin Guide](ADMIN_GUIDE.md).

---

## 10. Start the chat service

**The chatbot needs 5 services running simultaneously to answer questions.** Start each in a separate PowerShell window so you can watch logs and debug if needed.

| # | Service | Command / Action | Port | Notes |
|---|---------|------------------|------|-------|
| 1 | **SQL Server** | Windows Service (automatic) | — | Open **Services** app; confirm status is **Running** |
| 2 | **Qdrant** | `C:\qdrant\qdrant.exe` | 6333 | Keep window open; prints `listening on 0.0.0.0:6333` |
| 3 | **Ollama** | `ollama serve` | 11434 | May already be running in background |
| 4 | **Backend (FastAPI)** | `uvicorn app.main:app --host 0.0.0.0 --port 8000` | 8000 | Run from `backend/` folder |
| 5 | **Frontend (Streamlit)** | `streamlit run streamlit_app.py` | 8501 | Opens browser at `http://localhost:8501` |

**Detailed instructions for each service:**

### 10.1 Start SQL Server

SQL Server normally runs automatically as a Windows service after installation. To confirm it is running: press Windows key, type **Services**, open the Services app, find **SQL Server (MSSQLSERVER)** (or **SQL Server (SQLEXPRESS)**), and make sure its status is **Running**. If not, right-click it and choose **Start**.

### 10.2 Start Qdrant — *Window 1*

```powershell
cd C:\qdrant
.\qdrant.exe
```

Leave this window open. Qdrant is healthy when it prints that it is listening on `6333`. You can confirm in a browser by visiting `http://localhost:6333/` (you should get a small JSON/text response).

### 10.3 Start Ollama — *Window 2*

```powershell
ollama serve
```

Leave this window open. (On some Windows installs Ollama already runs in the background after install; if `ollama serve` says the address is already in use, that means it is already running and you can close this window.)

### 10.4 Start the backend (FastAPI) — *Window 3*

```powershell
cd "C:\path\to\enterprise-knowledge-hub\backend"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Leave this window open. When you see a line like `Uvicorn running on http://0.0.0.0:8000`, the backend is up.

### 10.5 Start the frontend (Streamlit) — *Window 4*

The frontend has its **own** small set of dependencies. The first time only, install them:

```powershell
cd "C:\path\to\enterprise-knowledge-hub\frontend"
python -m pip install -r requirements.txt
```

Then start it:

```powershell
python -m streamlit run streamlit_app.py
```

Streamlit will open your browser automatically at `http://localhost:8501`. If it does not open, type that address into your browser yourself.

> The frontend can run with the same Python you used for the backend, or its own virtual environment — either is fine. It only needs `streamlit` and `httpx`.

---

## 11. Verify everything works

1. **Stack smoke test (recommended).** From the **repo root** with `$env:PYTHONPATH = "backend"` set, run the built-in checker. It verifies SQL Server, Qdrant, both Ollama models, and the BGE-M3 embeddings in one go:

   ```powershell
   .\backend\.venv\Scripts\python.exe -m scripts.smoke_test
   ```

   A healthy stack prints `5/5 checks passed`.

2. **Backend health check.** In a browser, visit:

   ```
   http://localhost:8000/api/v1/health/detail
   ```

   You should get a JSON response that includes a `dependencies` section listing `sql_server` and `qdrant`. If both report healthy, your core stack is wired correctly. (A simpler `http://localhost:8000/health` is also available and always returns OK if the API process is up.)

3. **Open the chat website.** Go to `http://localhost:8501`. There is **no login** — anyone can use it, and the app opens directly into the chat window. If your backend is not on the default address, set the `API_BASE_URL` environment variable (default `http://localhost:8000`) before launching Streamlit.

4. **Ask a question.** Type a question about a document you ingested in step 9 and send it. You should get an answer with a **Citations** expander and a **Confidence** score. You can also attach a screenshot (PNG/JPG) and ask about it. If nothing relevant was ingested yet, you will see the exact message *"I could not find this information in the enterprise knowledge base."* — add the source to `knowledge_sources.yaml`, re-run ingestion (step 9), and try again.

If all four checks pass, your deployment is complete.

---

## 12. Troubleshooting (deployment)

| Symptom | Likely cause | What to do |
|---------|--------------|------------|
| `python` not recognized | Python not on PATH | Reinstall Python and tick "Add to PATH" (step 1.1). |
| Activation script blocked | PowerShell execution policy | Run `Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned`, or use the full `.\.venv\Scripts\python.exe` path. |
| `Target database is not up to date` | Ran `alembic revision --autogenerate` on a fresh DB | Don't run autogenerate. Just run `alembic upgrade head` (step 5). |
| `Login failed for user 'DOMAIN\\you'` (error 18456) | `.env` missing or set to Windows auth, but your Windows account has no SQL login | Create `backend\.env` (step 4.4). For SQL auth set `SQL_TRUSTED_CONNECTION=no` with valid `SQL_USER`/`SQL_PASSWORD`; ensure Mixed Mode auth is enabled and the login can access the DB. |
| `alembic upgrade` cannot connect | SQL Server not running / wrong `SQL_SERVER` | Start the SQL Server service; fix `SQL_SERVER` in `.env`; confirm the database exists. |
| Health check shows `sql_server` unhealthy with `08001 ... Named Pipes Provider`, but `sqlcmd -S tcp:localhost,1433` works | `tcp:` prefix used in `.env` (valid for `sqlcmd`, invalid for ODBC) | Remove the prefix. For a named instance use `localhost\MSSQLSERVER2022` (no port); for a default instance use `localhost` or `localhost,1433` (step 4.4). Then fully restart the backend so cached settings reload. |
| Health check shows `sql_server` unhealthy with `08001 ... TCP Provider ... actively refused it (10061)` | Pointing at a port nothing is listening on (e.g. mixing `\instance,port`, or a wrong static port) | Use the instance name without a port: `SQL_SERVER=localhost\MSSQLSERVER2022`. Ensure the **SQL Server Browser** service is running so the instance port resolves. Then fully restart the backend. |
| `scripts.ingest` fails on **every** file with `Named Pipes Provider ... connection to ... localhost`, but the API health check is healthy | No `.env` at the repo root, so ingestion used built-in defaults (`SQL_SERVER=localhost`) | Copy your config to the repo root: `Copy-Item backend\.env .env`, then re-run ingestion (step 9). The API reads `backend\.env`; ingestion reads the root `.env`. |
| ODBC / driver error | ODBC Driver 18 missing | Install it (step 1.3); confirm `SQL_DRIVER` in `.env` matches its name exactly. |
| `No module named scripts.ingest` (or `scripts.init_qdrant`) | Ran the script from the wrong folder | Run from the **repo root** with `$env:PYTHONPATH = "backend"` (steps 6 and 9). |
| `init_qdrant` or `ingest` fails to reach Qdrant | Qdrant not running | Start `qdrant.exe` first (step 10.2), then re-run the script. |
| `[WinError 10061] ... target machine actively refused it` | Qdrant not started, crashed, or wrong host/port | Start `C:\qdrant\qdrant.exe` and leave it running; verify with `curl http://localhost:6333/`; check `QDRANT_HOST`/`QDRANT_PORT` in `.env`. |
| Health detail shows qdrant unhealthy | Qdrant not started or wrong port | Confirm Qdrant is listening on `6333`; check `QDRANT_*` in `.env`. |
| Chat always returns the "could not find" message | Models not pulled, or nothing ingested yet | Run `ollama pull qwen2.5` and `ollama pull qwen2.5vl`; add a source to `knowledge_sources.yaml` and run `scripts.ingest`. |
| Ingestion `failed` count > 0 | Unsupported/corrupt file, or a URL that would not load | Check the log lines for the file/URL; confirm the extension is supported; lower URL `depth`. |
| First ingest or first question hangs ~1 minute | BGE-M3 embeddings model downloading | This is normal on first use; it caches into `models/`. |
| `yaml.scanner.ScannerError: found unknown escape character` | Windows path with backslashes in `knowledge_sources.yaml` | Use forward slashes (`C:/path/to/...`), single quotes (`'C:\path\to\...'`), or double backslashes (`"C:\\path\\to\\..."`) in your folder paths (step 8). |
| Attaching a screenshot does nothing useful | Vision model missing | Run `ollama pull qwen2.5vl`; confirm `OLLAMA_VISION_MODEL=qwen2.5vl` in `.env`. |
| First question after startup/idle is slow | Ollama is loading the model into memory (one-off cost) | Normal on the first call. Keep models resident with `OLLAMA_KEEP_ALIVE` (default `30m`, `-1` = always) and send a warm-up question after startup; see [Admin Guide](ADMIN_GUIDE.md) §8.5. |
| Chat shows "Ollama rejected the request…" after attaching an image | The image is corrupt, empty, or an unsupported format | Re-capture as a standard PNG/JPG and resend; the error is surfaced immediately (no retries). |

---

## 13. Where to go next

- **People asking questions** should read the [Chat User Guide](USER_GUIDE.md).
- **Whoever curates the knowledge** (editing `knowledge_sources.yaml`, running ingestion, changing the AI models) should read the [Knowledge & Ingestion Admin Guide](ADMIN_GUIDE.md).
- For a full reference of every feature, endpoint, setting, and FAQ, see the [Help Guide](HELP_GUIDE.md).
- Deeper technical/architecture docs live in the [`docs/`](docs/) folder.

---

## 14. Let colleagues reach it on your network

The steps above run the app for a single machine. To let colleagues on the same
network open the chat website from their own laptops, run the stack on one host
and share its address with `serve-webui.ps1` (at the repo root):

```powershell
.\serve-webui.ps1
```

This starts all five services and prints the shareable URL — `http://<HOSTNAME>:8501`
(plus the host's IP addresses). Only the Streamlit web UI is exposed to the
network; the backend, Qdrant, and Ollama stay on `localhost`. The chatbot is
**anonymous** (no login), so anyone who can reach that URL can ask questions.

> **Firewall (security).** `serve-webui.ps1` never changes your firewall. It only
> **checks** whether inbound TCP `8501` is already allowed and, if it is not,
> prints the exact steps for you or your administrator to add the rule manually
> (an elevated one-line `New-NetFirewallRule`, or the `wf.msc` GUI — Domain and
> Private profiles only). Re-run the script after the rule is added to confirm
> the port is open. Stop sharing at any time with `.\serve-webui.ps1 -Stop`.
