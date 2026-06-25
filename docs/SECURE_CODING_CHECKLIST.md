# Secure Coding Checklist

## Purpose
Mandatory security checklist for every change in the Enterprise Knowledge Hub.
Complete the relevant sections before requesting review.

## Local-First Compliance
1. [ ] No cloud LLM APIs (no OpenAI or other hosted inference).
2. [ ] No cloud embeddings; embeddings run locally (BGE-M3).
3. [ ] No cloud vector database; Qdrant runs locally.
4. [ ] No external transmission of enterprise content.

## Anonymous Chat & Content Exposure
1. [ ] Chat path stays anonymous — no auth header, principal, or role check added.
2. [ ] No per-user retrieval filter introduced on the chat path.
3. [ ] Only intentionally-shareable content is declared in `knowledge_sources.yaml`.
4. [ ] Classification labels are applied as ingestion-time metadata, not relied on as a query-time access gate.
5. [ ] `cors_allow_origins` restricted to the trusted frontend origin.

## Data Integrity and Storage
1. [ ] SQL Server remains the source of truth.
2. [ ] Qdrant stores only vectors and retrieval metadata.
3. [ ] Stable identifiers (document_id, chunk_id) used across both stores.
4. [ ] Dual-store writes are idempotent and reconcilable.

## Injection and Query Safety
1. [ ] All SQL uses parameterized queries.
2. [ ] No string concatenation of user input into queries.
3. [ ] ORM/queries validated against injection patterns.

## Input Validation
1. [ ] All API inputs validated with Pydantic schemas (length bounds on `message`, `history`, `top_k`).
2. [ ] Ingestion inputs validated (file type, size, content limits).
3. [ ] Image input decoded safely at the boundary; malformed/oversized payloads rejected.
4. [ ] Crawler/tool output and image-extracted text treated as untrusted input.
5. [ ] SSRF protections applied for crawling (HTTPS-only, no internal targets).

## Secrets and Logging
1. [ ] No secrets or credentials in source or logs.
2. [ ] No full document or chunk contents written to logs.
3. [ ] Structured logs include correlation IDs, not sensitive payloads.

## Auditing
1. [ ] Operational events emitted for ingest, crawl, search, and retries.
2. [ ] Records include action, resource, timestamp, and context (no per-user identity required on the anonymous chat path).

## Generation Safety
1. [ ] Answers are grounded strictly in retrieved context.
2. [ ] Citation fields included: source document, page, section, confidence.
3. [ ] Missing evidence returns the exact required fallback sentence.
4. [ ] Prompt-injection risks from retrieved/crawled content are mitigated.

## OWASP Top 10 Review
1. [ ] Access control reviewed (anonymous by design; exposure controlled at the network boundary).
2. [ ] Injection reviewed.
3. [ ] Security misconfiguration reviewed (CORS, bind interface).
4. [ ] SSRF reviewed (crawler paths).
5. [ ] Logging/monitoring adequacy reviewed.

## Sign-Off
1. [ ] All applicable items above are checked.
2. [ ] Security tests added/updated for security-affecting changes.
3. [ ] Reviewer confirms no guardrail violations.
