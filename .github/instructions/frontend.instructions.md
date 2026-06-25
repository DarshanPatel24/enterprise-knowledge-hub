---
applyTo: "frontend/**"
---

# Frontend Engineering Instructions (Streamlit)

## Role of the Frontend
1. Streamlit is the internal user interface only.
2. The frontend must not contain business logic or direct database/vector access.
3. All data operations go through the backend V1 API.

## API Usage
1. Use a single API client module for all backend calls.
2. Never call SQL Server, Qdrant, or Ollama directly from the frontend.
3. Pass the authenticated user context to the backend for RBAC enforcement.
4. Handle API errors gracefully with clear user-facing messages.

## Pages and Structure
1. Keep pages focused:
   - Search: query input, filters, answer panel, citations.
   - Documents: upload, indexing status, source metadata.
   - Admin: source and job management (role-restricted).
   - Audit: access, query, and job logs (role-restricted).
2. Reuse shared UI helpers via utility modules.

## Security and Visibility
1. Enforce role-aware visibility of pages and actions.
2. Do not expose restricted actions to unauthorized roles.
3. Never display content the backend did not authorize.
4. Always render citation fields: source document, page, section, confidence.

## UX Requirements
1. Show the exact fallback message when the backend returns no evidence:
   I could not find this information in the enterprise knowledge base.
2. Keep latency-sensitive interactions responsive with clear loading states.
3. Avoid storing sensitive data in client session beyond what is required.

## Quality
1. Keep UI code typed where practical and modular.
2. Add lightweight tests/utilities for formatting and API client behavior.
3. Avoid duplicating logic across pages; extract shared helpers.
