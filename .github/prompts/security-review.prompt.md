---
mode: agent
description: Perform a structured security review for Enterprise Knowledge Hub changes.
---

# Security Review Prompt

Use this prompt to perform a security review of a change set.

## Inputs to Provide
1. Description of the change and affected components.
2. Whether the change touches authentication, authorization, retrieval, or data access.
3. Relevant files and endpoints.

## Review Checklist
1. Access Control
   - RBAC enforced before retrieval/data access.
   - Classification filtering (Public, Internal, Confidential, Restricted) applied.
   - No path returns content the user is not authorized to see.
2. Data Handling
   - SQL Server remains source of truth; Qdrant only stores projections.
   - Parameterized SQL only; no string-concatenated queries.
   - Stable identifiers and reconcilable dual-store writes.
3. Local-First Compliance
   - No cloud AI, cloud embeddings, or cloud vector services.
   - No external transmission of enterprise content.
4. Input Validation
   - All boundary inputs (API, ingestion, crawler) validated.
   - Crawler/tool output treated as untrusted.
5. Logging and Secrets
   - No secrets, credentials, or full document contents logged.
   - Audit events emitted for search, access, ingest, crawl, admin actions.
6. OWASP Top 10
   - Injection, broken access control, SSRF, and misconfiguration checks addressed.

## Output Expectations
1. List findings by severity (critical, high, medium, low).
2. Provide concrete remediation steps for each finding.
3. Confirm whether the change is safe to merge or must be revised.
4. Flag any prompt-injection or untrusted-content risks explicitly.
