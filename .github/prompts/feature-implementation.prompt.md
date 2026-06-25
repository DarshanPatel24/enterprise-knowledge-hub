---
mode: agent
description: Implement an Enterprise Knowledge Hub feature with enterprise standards.
---

# Feature Implementation Prompt

Use this prompt to implement a feature in the Enterprise Knowledge Hub.

## Inputs to Provide
1. Feature name and goal.
2. Target sprint and story ID (for example S2-3).
3. Affected layers (domain, data, repositories, services, api, jobs, frontend).
4. Acceptance criteria.

## Required Process
1. Restate the feature scope and confirm alignment with plan.md.
2. Identify the correct architectural layer and file placement.
3. List the design decisions and trade-offs before coding.
4. Implement complete, production-grade code:
   - full type hints
   - Pydantic models for contracts
   - structured logging with correlation IDs
   - explicit, typed error handling
5. Enforce guardrails:
   - local-first only (no cloud AI/vector/embedding services)
   - RBAC + classification filtering before retrieval
   - SQL Server as source of truth; Qdrant as projection
   - hierarchical semantic chunking only
   - answers include source, page, section, confidence
6. Provide tests:
   - unit tests for new logic
   - integration tests for cross-component flows
   - security tests for access-control changes
7. Summarize what changed and how it was verified.

## Output Expectations
1. Code that follows backend/frontend/sql/tests instructions.
2. No speculative features beyond scope.
3. Clear mapping from acceptance criteria to implemented behavior.
4. Notes on any follow-up or risks.
