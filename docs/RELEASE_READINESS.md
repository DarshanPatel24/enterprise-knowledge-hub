# Release Readiness

This checklist captures the production-readiness posture of the Enterprise
Knowledge Hub backend. It is the canonical gate before promoting a build.

## Functional Completeness

- [x] Offline document and website ingestion with hierarchical semantic
      chunking via `scripts.ingest` (folders + URLs from `knowledge_sources.yaml`).
- [x] Per-source crawler `scope` field (`domain` / `document`): `document` scope
      restricts the BFS to the document family seeded from the start page,
      blocking portal home, search, faceted-filter traps, and other publications.
      Used for Fluid Topics-style documentation portals.
- [x] Local embeddings (BGE-M3) and dual-store persistence (SQL Server + Qdrant).
- [x] Hybrid retrieval (dense → BM25 → RRF → optional rerank), no per-user filter.
- [x] Grounded local generation with citations and confidence, and the mandated
      fallback when evidence is absent.
- [x] Anonymous multimodal chat: text + optional image input, routed to
      `qwen2.5` (text) or `qwen2.5vl` (vision).
- [x] Source-keyed ingestion: new / replaced / skipped / pruned handling keeps
      the index consistent with the declared sources.
- [x] Single Streamlit Chat page (no login).

## Reliability & Resilience

- [x] Retry with exponential backoff and jitter on transient infrastructure
      calls (Ollama generation, Qdrant upsert/search).
- [x] Dead-letter capture (`FailedEvents`) for failed folder/crawl events, with
      operator resolution via SQL/runbook procedures.
- [x] Idempotent, content-hash-keyed ingestion; SQL↔Qdrant reconciliation job.
- [x] Graceful scheduler startup and per-item failure isolation.
- [x] Retention cleanup for old processing jobs and resolved dead-letter events.

## Security

- [x] Local-first: no cloud LLM/embeddings/vector DB; no external content
      transmission.
- [x] Anonymous chat by design; exposure controlled at the network boundary;
      only intentionally-shareable content is ingested.
- [x] Multimodal input validated and decoded safely; images processed locally.
- [x] Parameterized SQL only; boundary input validation; HTTPS-only sources.
- [x] No secrets or full document contents in logs.
- [x] OWASP Top 10 mitigations documented in [SECURITY.md](SECURITY.md).

## Observability

- [x] Liveness (`/health`) and readiness (`/api/v1/health/detail`) probes.
- [x] In-process metrics counters surfaced through structured logs.
- [x] Structured JSON logging with per-request correlation IDs.
- [x] Centralized domain-exception → HTTP status mapping.

## Quality Gates

- [x] Unit and integration test suite green (`pytest -q`).
- [x] Stub-based end-to-end tests (`pytest -m e2e`) — no external infra required.
- [x] Stub-based load/concurrency tests (`pytest -m load`).
- [x] Security tests under `tests/security/` — not weakened or skipped.

### Verification Evidence Snapshot (2026-06-27)

- `ruff check backend`: **passed**.
- `pytest backend/tests`: **176 passed**.
- `pytest backend/tests -m "not performance and not load"`: **171 passed, 5 deselected**.
- `pytest backend/tests -m e2e`: **5 passed, 171 deselected**.
- `pytest backend/tests -m load`: **3 passed, 173 deselected**.

## Pre-Deployment Verification

Run from `backend/`:

```powershell
.\.venv\Scripts\python.exe -m pytest -q          # full suite
.\.venv\Scripts\python.exe -m pytest -m e2e      # end-to-end (stubbed)
.\.venv\Scripts\python.exe -m pytest -m load     # load (stubbed)
```

Confirm external dependencies before serving traffic:

- [ ] SQL Server reachable; `scripts/ensure_db.py` creates the database automatically (`deploy.ps1 -Mode Setup` runs this); schema migrated (Alembic `upgrade head`).
- [ ] Qdrant reachable; collection present (`python -m scripts.init_qdrant`).
- [ ] Ollama reachable with `qwen2.5` and `qwen2.5vl` pulled.
- [ ] BGE-M3 model available in `embedding_cache_dir`.
- [ ] Knowledge ingested (`python -m scripts.ingest`); `python -m scripts.smoke_test` passes.
- [ ] `GET /api/v1/health/detail` returns healthy and a sample chat returns a grounded answer.

## Configuration Review

- [ ] `app_env` set appropriately for the target environment.
- [ ] `cors_allow_origins` restricted to the trusted frontend origin.
- [ ] SQL connection encrypted (`sql_encrypt=yes`).
- [ ] Retry, scheduler, and retention settings reviewed for the environment.
- [ ] Runtime router surface validated as `health` + `chat` only; dormant legacy routes remain unregistered.

## Known Operational Notes

- The scheduler is **disabled by default** (`scheduler_enabled=False`); the chat
  deployment runs without it and refreshes the index by running `scripts.ingest`
  out of band (e.g. via Windows Task Scheduler).
- Dead-letter events require manual operator resolution after remediation.
- Retention cleanup (only when the scheduler is enabled) permanently deletes old
  completed jobs and resolved dead-letter rows after `cleanup_retention_days`.

## Go/No-Go Sign-Off (required)

Complete before production cutover:

- [ ] Product owner sign-off: UAT scenarios passed with acceptable citation quality.
- [ ] Engineering sign-off: deployment surface confirmed (`health` + `chat` only), smoke tests pass.
- [ ] Operations sign-off: ingestion schedule, ownership, and escalation path assigned.
- [ ] Security sign-off: local-first controls and input-validation controls verified.
- [ ] Risks documented: any known limitations accepted with owners and target dates.

Any proposal to re-activate dormant legacy routes (`documents`, `sources`,
`search`, `jobs`, `audit`, `admin`) requires explicit product, architecture,
and security approval before release.

## Product UAT Scenario Pack (minimum)

Run and record at least 10 scenarios before Product sign-off:

- [ ] 3 informational queries (definition/how-it-works) with grounded citations.
- [ ] 3 troubleshooting/how-to queries that require stepwise responses.
- [ ] 2 follow-up/multi-turn queries that depend on prior chat context.
- [ ] 1 image-assisted query where the screenshot changes the answer.
- [ ] 1 no-evidence query that returns the exact mandated fallback.

For each scenario, capture: prompt, answer quality verdict, citation quality,
confidence behavior, and pass/fail.

### UAT Execution Log (fill before Product sign-off)

| Scenario ID | Prompt summary | Type (info/how-to/follow-up/image/fallback) | Verdict (Pass/Fail) | Citation quality (Good/Needs work) | Confidence behavior (Expected/Unexpected) | Notes |
|-------------|----------------|----------------------------------------------|---------------------|-------------------------------------|--------------------------------------------|-------|
| UAT-01 | | | | | | |
| UAT-02 | | | | | | |
| UAT-03 | | | | | | |
| UAT-04 | | | | | | |
| UAT-05 | | | | | | |
| UAT-06 | | | | | | |
| UAT-07 | | | | | | |
| UAT-08 | | | | | | |
| UAT-09 | | | | | | |
| UAT-10 | | | | | | |

## Approval Register (final gate)

| Function | Owner | Decision (Go/No-Go) | Date | Evidence reference | Notes |
|----------|-------|---------------------|------|--------------------|-------|
| Product | | | | UAT Execution Log | |
| Engineering | | | | Verification Evidence Snapshot | |
| Operations | | | | OPERATIONS.md ownership + alerting | |
| Security | | | | SECURITY.md controls check | |

Release decision is valid only when all four functions record **Go** or an
explicitly accepted risk is documented with owner and due date.
