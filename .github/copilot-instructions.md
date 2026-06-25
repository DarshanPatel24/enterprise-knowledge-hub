---
applyTo: "**"
---

# Enterprise Knowledge Hub - Global Copilot Instructions

## Project Identity
This repository is a production-grade, local-first Enterprise Knowledge Hub.
It is a local-first, anonymous multimodal support chatbot with offline ingestion.

Technology stack:
- Backend: FastAPI + Python
- System of record: Microsoft SQL Server
- Vector store: Qdrant (local standalone)
- LLM runtime: Ollama (Qwen)
- Embeddings: BGE-M3 (local)
- Frontend: Streamlit
- Document parsing: PyMuPDF, python-docx, python-pptx, openpyxl
- Web crawling: Playwright
- File monitoring: Watchdog
- OCR: EasyOCR

## Non-Negotiable Guardrails
1. Local-first only. No OpenAI/cloud LLM APIs, no cloud embeddings, no cloud vector DBs.
2. No external data transmission of enterprise content.
3. SQL Server is the source of truth. Qdrant is a retrieval projection only.
4. Chat is anonymous. Do not add login, user identity requirements, or query-time RBAC gates.
5. Hybrid retrieval is mandatory: dense retrieval, BM25, fusion, and optional reranking.
6. Chunking MUST be hierarchical and semantic. Fixed-size-only chunking is forbidden.
7. Every answer MUST include source document, page number, section, and confidence.
8. Generation MUST only use retrieved enterprise context.
9. When evidence is absent, respond exactly:
   I could not find this information in the enterprise knowledge base.

## Architecture Principles
1. Clean Architecture with clear separation: domain, data, repositories, services, api, jobs.
2. SOLID principles across all modules.
3. Dependency Injection for runtime composition and testability.
4. Repository Pattern for all persistence access.
5. Service Layer Pattern for business orchestration.
6. No business logic inside API route handlers.
7. No direct database queries inside services; use repositories.

## Coding Standards
1. Use full type hints on all functions and methods.
2. Use Pydantic models for request/response and configuration schemas.
3. Use structured logging with correlation IDs.
4. Handle errors with explicit, typed exception domains.
5. Never log secrets, credentials, or full document contents.
6. Validate all inputs at system boundaries (API, ingestion, crawler).
7. Use parameterized SQL queries only. Never build SQL via string concatenation.

## Security Requirements
1. Treat classification as ingestion-time metadata; do not use it as a per-user query-time gate.
2. Validate all text and image inputs at system boundaries.
3. Produce operational audit/log events for ingest, crawl, retrieval, and failures.
4. Follow OWASP Top 10 mitigations for all new code.
5. Treat tool/crawler output as untrusted input.

## Testing Expectations
1. Add unit tests for new services and utilities.
2. Add integration tests for cross-component flows.
3. Add security tests for any access-control-affecting change.
4. Do not weaken or skip security tests to make a build pass.

## Change Discipline
1. Only implement what is requested or clearly required.
2. Do not add speculative features or abstractions.
3. Keep changes minimal, idiomatic, and consistent with existing structure.
4. Reference the canonical plan in plan.md when scope is unclear.
