---
applyTo: "**/*.sql"
---

# SQL Server Engineering Instructions

## Role of SQL Server
1. SQL Server is the system of record for all governed entities.
2. It stores users, roles, permissions, documents, versions, chunks, ACLs,
   folder sources, website sources, crawl jobs, processing jobs, and audit logs.
3. Qdrant is a downstream retrieval projection, never the source of truth.

## Schema Standards
1. Use explicit primary keys and stable identifiers (`document_id`, `chunk_id`).
2. Persist `content_hash` and source timestamps for change detection.
3. Persist `classification` with allowed values: Public, Internal, Confidential, Restricted.
4. Maintain chunk-level ACL projection (ChunkACL) for pre-retrieval filtering.
5. Use foreign keys and indexes aligned to query and filter patterns.
6. Use UTC timestamps consistently.

## Migration Discipline
1. All schema changes go through versioned migrations.
2. Migrations must be forward-only and reproducible.
3. Never apply ad hoc manual schema changes to shared environments.
4. Seed data (roles/permissions) must be idempotent.

## Security Requirements
1. Use parameterized queries exclusively; never concatenate user input into SQL.
2. Grant least-privilege database accounts to the application.
3. Do not store secrets in plain SQL scripts committed to the repo.
4. Ensure audit tables capture user, action, resource, timestamp, and context.

## Full-Text and Retrieval Support
1. Maintain full-text indexing on chunk content for BM25-style lexical retrieval.
2. Keep classification and ACL columns indexed for fast pre-filtering.
3. Ensure delete/tombstone propagation paths exist for removed content.

## Performance and Integrity
1. Add indexes for common filters: classification, source_type, document_id.
2. Use transactions for multi-table writes to preserve consistency.
3. Provide reconciliation-friendly fields to detect SQL/Qdrant drift.
