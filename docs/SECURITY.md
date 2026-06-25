# Security

Enterprise Knowledge Hub is a local-first, **anonymous** multimodal chatbot.
Its security posture centers on three things: nothing leaves the local
environment, answers are strictly grounded in ingested enterprise content, and
all inputs are validated at the boundary. There is no login and no per-user
access control at chat time — every visitor sees the same knowledge base.

## Local-First Guarantees

- No cloud LLM APIs, no cloud embeddings, no cloud vector databases.
- No external transmission of enterprise content.
- All models (LLM via Ollama — `qwen2.5` and `qwen2.5vl`; BGE-M3 embeddings;
  optional reranker) and data stores (SQL Server, Qdrant) run locally.
- Generation uses **only** retrieved enterprise context. When evidence is
  absent, the system returns the exact mandated fallback rather than inventing
  an answer.

## Anonymous Request Handling

- The chat endpoint is **unauthenticated**. There is no principal, no session,
  and no role check on the chat path.
- All indexed content is equally retrievable by any caller. Do not ingest
  material that must not be shown to every user of the chat UI.
- Restrict exposure at the **deployment boundary** instead (bind to localhost or
  a trusted network, front with a reverse proxy / network ACLs as needed).
- `cors_allow_origins` must be limited to the trusted frontend origin
  (default `http://localhost:8501`).

## Data Classification (ingestion-time metadata)

Documents carry a classification label (Public, Internal, Confidential,
Restricted) recorded at **ingestion time** from `knowledge_sources.yaml`. In the
anonymous chatbot this label is **descriptive metadata only** — it is *not* a
query-time access gate. Because retrieval applies no per-user filter, treat the
contents of the knowledge base as visible to anyone who can reach the chat UI,
regardless of label.

## Answer Grounding

- Retrieval is hybrid: dense retrieval → BM25 → RRF fusion → optional reranking.
  No user-level filter is applied (the search receives `None` filters).
- Generation is constrained to retrieved context with citations (source
  document, page, section, heading path) and a confidence score.
- When no supporting evidence is found, the response is exactly:

  > I could not find this information in the enterprise knowledge base.

## Multimodal Input Safety

- Image input is accepted as base64-encoded data in the request body and decoded
  at the boundary; malformed images are rejected immediately (Ollama returns a
  `400`, surfaced as a validation error without retries) and oversized payloads
  are rejected by a server-side length bound on `image_b64` (~9.5 MB decoded),
  independent of the frontend resize.
- The frontend resizes images to ≤1280px and re-encodes to PNG before sending,
  limiting payload size and normalizing format.
- Images are processed locally by `qwen2.5vl` via Ollama and are never
  transmitted off-host.
- Treat text extracted from images and from crawled/ingested content as
  **untrusted input** for prompt-injection purposes; generation remains bounded
  to answering from retrieved context.

## Input Validation & Injection Defense

- All inputs are validated at system boundaries (API request models, ingestion,
  crawler) using Pydantic schemas, including length bounds on `message`,
  `history`, `top_k`, and the base64 `image_b64` payload.
- **Parameterized SQL only** — queries are built with SQLAlchemy expressions;
  no string concatenation of SQL.
- Crawler and tool output is treated as **untrusted input**.
- Website sources for offline ingestion are restricted to HTTPS.

## Operational Auditing

`AuditService` and structured logs record operational events (ingestion, crawl,
search, retries) for diagnostics. Because the chat path is anonymous, these are
**operational records**, not per-user accountability trails. Audit writes never
include secrets or full document contents.

## Resilience as a Security Property

- Transient infrastructure failures retry with bounded backoff and jitter,
  preventing partial/inconsistent writes from propagating.
- Failed folder-ingestion and crawl events are captured in the dead-letter
  table (`FailedEvents`) rather than silently dropped, preserving a trail for
  operator review.

## Secrets & Logging

- Secrets, credentials, and full document contents are **never** logged.
- Structured logs carry correlation IDs for traceability without exposing
  sensitive payloads.

## OWASP Top 10 Alignment

| Risk | Mitigation |
|------|------------|
| A01 Broken Access Control | No per-user access control by design (anonymous); exposure controlled at the network boundary; only intentionally-shareable content is ingested. |
| A02 Cryptographic Failures | Encrypted SQL connections (`sql_encrypt=yes`); no secrets in logs. Note: `sql_trust_server_certificate=yes` is a local-deployment default that skips certificate validation — set it to `no` with a trusted certificate when SQL Server is remote. |
| A03 Injection | Parameterized SQL; boundary validation; untrusted crawler/image input. |
| A04 Insecure Design | Clean architecture; mandated grounding/fallback; local-only models. |
| A05 Security Misconfiguration | Centralized typed config; explicit CORS origins; bind to trusted interfaces. |
| A06 Vulnerable Components | Local, pinned dependencies; minimal external surface. |
| A07 Auth Failures | No authentication surface on the chat path (anonymous by design); secure the network boundary. |
| A08 Integrity Failures | Idempotent, source-keyed ingestion; SQL↔Qdrant reconciliation. |
| A09 Logging/Monitoring Failures | Structured logs, operational metrics, health probes. |
| A10 SSRF | HTTPS-only sources; crawler output treated as untrusted (offline ingestion only). |

## Testing

Security-affecting changes are covered by tests under `backend/tests/security/`.
Security tests must not be weakened or skipped to make a build pass.
