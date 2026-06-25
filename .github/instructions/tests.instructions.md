---
applyTo: "**/tests/**"
---

# Testing Engineering Instructions

## Test Pyramid
1. Unit tests: fast, isolated, mock external systems (SQL, Qdrant, Ollama, embeddings).
2. Integration tests: validate cross-component flows with real-ish wiring.
3. Security tests: validate authorization boundaries and leakage prevention.
4. Performance tests: baseline latency and ingestion throughput for medium scale.

## Coverage Expectations
1. Every new service or utility has unit tests.
2. Every cross-component flow (ingest, crawl, retrieve, generate) has integration tests.
3. Every access-control-affecting change has a security test.
4. Do not weaken or delete security tests to make a build pass.

## Mandatory Test Scenarios
1. Parsers: each supported format (PDF, DOCX, PPTX, XLSX, CSV, HTML, Image/OCR).
2. Chunking: hierarchy, section/page metadata, and parent-child relationships preserved.
3. Anonymous chat path: requests succeed without identity headers; no query-time role gating assumptions.
4. Retrieval: dense + BM25, RRF fusion, and reranking behavior.
5. Generation: grounded answers include source, page, section, confidence.
6. Multimodal: image-assisted chat routes correctly and returns grounded citations.
7. Fallback: missing evidence returns the exact required sentence.

## Test Quality Rules
1. Tests must be deterministic and independent.
2. Use fixtures for setup/teardown; avoid shared mutable state.
3. Assert on behavior and contracts, not incidental implementation details.
4. Name tests to describe scenario and expected outcome.

## Tooling
1. Use pytest as the test runner.
2. Provide a `conftest.py` with shared fixtures and fakes.
3. Keep external system access behind interfaces to enable mocking.
