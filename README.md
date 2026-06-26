# Enterprise Knowledge Hub

A **local-first**, **anonymous** technical-support chatbot. Anyone can open it in a browser and ask a question — in plain language, optionally with a screenshot attached — and get a grounded answer with **citations and a confidence score**, drawn only from your organization's own documents and web pages. There is no login, and nothing ever leaves your environment.

Knowledge is loaded by a **separate offline ingestion step** you run yourself: point it at your folders and URLs, and it embeds and indexes them for the chatbot to search.

**Stack:** FastAPI · Microsoft SQL Server · Qdrant · Ollama (Qwen 2.5 + Qwen 2.5 VL) · BGE-M3 embeddings · Streamlit.

---

## 📚 Documentation

Start here — pick the guide that matches what you want to do:

| Guide | Read this if you want to… |
|-------|---------------------------|
| **[Chat User Guide](USER_GUIDE.md)** | Use the chatbot: ask questions and attach screenshots. No login, no technical background needed. |
| **[Knowledge & Ingestion Admin Guide](ADMIN_GUIDE.md)** | Curate the knowledge: edit `knowledge_sources.yaml`, run ingestion, and connect/change the AI models. |
| **[Deployment Guide](DEPLOYMENT_GUIDE.md)** | Install and run everything from scratch on Windows, step by step. |
| **[Help Guide](HELP_GUIDE.md)** | Find anything: complete reference of the chat screen, API, settings, FAQ, and glossary. |

### Deeper technical references

The [`docs/`](docs/) folder contains engineering-focused documentation:

- [Architecture](docs/ARCHITECTURE.md)
- [API](docs/API.md)
- [Operations](docs/OPERATIONS.md)
- [Security](docs/SECURITY.md)
- [Release Readiness](docs/RELEASE_READINESS.md)

---

## 🧩 How it fits together

```mermaid
flowchart LR
    subgraph Offline["Offline ingestion (run on demand)"]
        SRC[Folders + URLs<br/>knowledge_sources.yaml] --> ING[scripts.ingest]
        ING --> EMB[BGE-M3 embeddings]
    end
    ING --> SQL[(SQL Server)]
    ING --> QD[(Qdrant)]
    User([Anyone]) --> FE[Streamlit chat :8501]
    FE --> BE[FastAPI chat API :8000]
    BE --> SQL
    BE --> QD
    BE --> OL[Ollama<br/>qwen2.5 + qwen2.5vl]
```

Two AI models are used deliberately: **BGE-M3** turns text into embeddings (during ingestion and for every question), **Qwen 2.5** writes the answers, and **Qwen 2.5 VL** reads any attached screenshot.

---

## ⚡ Quick start

New here? Follow the [Deployment Guide](DEPLOYMENT_GUIDE.md) end to end. In short:

1. Install prerequisites: Python 3.11+, ODBC Driver 18, SQL Server, Qdrant, Ollama.
2. Create the `EnterpriseKnowledgeHub` database.
3. Set up the backend (venv, `pip install -r requirements.txt`, copy `.env.example` → `.env`, keep `SCHEDULER_ENABLED=false`). Also copy `backend\.env` to the **repo root** (`Copy-Item backend\.env .env`) so the offline ingestion script finds it — see [Deployment Guide](DEPLOYMENT_GUIDE.md) §4.4.
4. Create tables: `alembic upgrade head`.
5. Initialize the vector store (from the repo root with `PYTHONPATH=backend`): `python -m scripts.init_qdrant`.
6. Pull the two models: `ollama pull qwen2.5` and `ollama pull qwen2.5vl`.
7. List your sources in `knowledge_sources.yaml`, then ingest: `python -m scripts.ingest` (try `--dry-run` first).
8. Start Qdrant, Ollama, the backend (`uvicorn`), and the frontend (`streamlit`).
9. Verify: `http://localhost:8000/api/v1/health/detail`, then open the **Chat** page at `http://localhost:8501`.

---

## 🔒 Principles

- **Local-first:** no cloud LLMs, embeddings, or vector DBs. Enterprise content never leaves your environment.
- **Anonymous:** no login and no user accounts. The chatbot is open to whoever can reach it on your network.
- **Grounded:** answers come only from retrieved enterprise context, always with sources. When there is no evidence, the system replies exactly: *"I could not find this information in the enterprise knowledge base."*
- **Offline ingestion:** knowledge is added deliberately by running the ingestion script — there is no automatic crawling. Re-running ingestion replaces changed documents and prunes deleted ones, so the index never bloats.
- **Configurable generation:** the assistant's system prompt and sampling parameters (temperature, top-p, etc.) are tunable via `.env`, with an optional baked Ollama model — while the no-evidence fallback guardrail is always enforced. See the [Admin Guide](ADMIN_GUIDE.md) §8.3.
- **Responsive & resilient:** models are kept resident between questions (`OLLAMA_KEEP_ALIVE`) to avoid slow reloads, and an invalid image fails fast with a clear message instead of retrying. Measure latency on your hardware with `scripts.benchmark_ollama`. See the [Admin Guide](ADMIN_GUIDE.md) §8.5.

