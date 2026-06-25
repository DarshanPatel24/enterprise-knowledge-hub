# API Reference

Base URL: `http://{api_host}:{api_port}` (defaults `0.0.0.0:8000`).
All v1 endpoints are under `/api/v1`. Interactive docs are served by FastAPI at
`/docs` (Swagger UI) and `/redoc`.

The API surface is intentionally small: **health** and **chat**. The chatbot is
anonymous, so there is no authentication and no admin/user/document/source
endpoints.

## Authentication

**None.** All endpoints are anonymous — there are no auth headers, no principal,
and no role checks. Every request is processed identically. (Restrict network
exposure at the deployment boundary if needed.)

## Correlation IDs

Every response includes an `X-Correlation-Id` header. Supply your own via the
`X-Correlation-Id` request header to trace a call across logs; otherwise one is
generated per request.

## Error Model

Domain errors return a consistent envelope:

```json
{ "error": "ValidationError", "message": "...", "details": "..." }
```

| Exception            | HTTP status |
|----------------------|-------------|
| `ValidationError`    | 400         |
| `NotFoundError`      | 404         |
| `RepositoryError`    | 500         |
| `InfrastructureError`| 503         |

---

## Health

| Method | Path                     | Description                              |
|--------|--------------------------|------------------------------------------|
| GET    | `/health`                | Liveness probe; API process responsive.  |
| GET    | `/api/v1/health/detail`  | Readiness probe; checks SQL + Qdrant.    |

`/api/v1/health/detail` returns a `dependencies` section reporting the
reachability of `sql_server` and `qdrant`.

## Chat — `/api/v1/chat`

| Method | Path | Description                                              |
|--------|------|----------------------------------------------------------|
| POST   | `/`  | Answer a question with grounded, multimodal RAG.         |

### Request — `ChatRequest`

```json
{
  "message": "How do I restart the indexing service?",
  "history": [
    { "role": "user", "content": "..." },
    { "role": "assistant", "content": "..." }
  ],
  "image_b64": null,
  "top_k": 10
}
```

| Field | Type | Required | Constraints | Description |
|-------|------|----------|-------------|-------------|
| `message` | string | yes | 1–4000 chars | The user's question. |
| `history` | array | no | ≤ 20 items | Prior turns; each `{ "role": "user"\|"assistant", "content": "…" }` (content 1–8000 chars). |
| `image_b64` | string \| null | no | — | Base64-encoded PNG of an attached image (no data-URI prefix). |
| `top_k` | integer | no | 1–50 (default 10) | Retrieval candidate count. |

### Response — `ChatResponse`

```json
{
  "answer": "1. …\n2. …",
  "citations": [
    {
      "title": "IT Runbook",
      "source_locator": "C:/SharePointSync/IT-Runbooks/indexing.pdf",
      "page_number": 4,
      "section_name": "Recovery",
      "heading_path": "Operations > Recovery",
      "score": 0.83
    }
  ],
  "confidence": 0.83,
  "fallback_used": false
}
```

| Field | Type | Description |
|-------|------|-------------|
| `answer` | string | Generated answer, or the exact fallback string. |
| `citations` | array of `CitationResponse` | Sources behind the answer. |
| `confidence` | float | 0.0–1.0; `0.0` when the fallback is used. |
| `fallback_used` | boolean | True when the answer is the mandated fallback. |

`CitationResponse`: `title` (string), `source_locator` (string),
`page_number` (int \| null), `section_name` (string \| null),
`heading_path` (string \| null), `score` (float).

When no evidence supports an answer, `answer` is exactly:

> I could not find this information in the enterprise knowledge base.

### Behavior notes

- The endpoint passes `user_id = None` (anonymous) into generation; there is no
  per-user filtering.
- The most recent turns of `history` are used as conversation context.
- When `image_b64` is present, the local vision model (`qwen2.5vl`) interprets
  the image alongside the text; otherwise the text model (`qwen2.5`) is used.

---

## Not part of this API

The earlier governed platform exposed documents, sources, search, jobs, audit,
and admin (users/roles/dead-letter/metrics) endpoints. Those are **removed** in
the anonymous chatbot. Knowledge is loaded out-of-band by the offline ingestion
tooling — see [OPERATIONS.md](OPERATIONS.md) and the
[Knowledge & Ingestion Admin Guide](../ADMIN_GUIDE.md).

Some legacy route modules still exist in the codebase for history, but they are
not registered by the running app and are not part of the supported contract.
`app/main.py` is the runtime source of truth for exposed routers.
