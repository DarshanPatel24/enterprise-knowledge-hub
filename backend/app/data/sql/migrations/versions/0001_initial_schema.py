"""Initial schema: core knowledge, RBAC, ingestion, and audit tables.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-06-24

Creates the twelve foundational tables of the system of record. The
``FailedEvents`` dead-letter table is added separately in revision
``0002_add_failed_events``. Column types, nullability, defaults, indexes, and
constraints mirror the SQLAlchemy ORM models in ``app.data.sql.models``.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None

_UTC_NOW = sa.text("SYSUTCDATETIME()")


def upgrade() -> None:
    op.create_table(
        "Users",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("username", sa.String(256), nullable=False, unique=True),
        sa.Column("email", sa.String(320), nullable=True),
        sa.Column("windows_sid", sa.String(256), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=_UTC_NOW),
    )
    op.create_index("ix_users_windows_sid", "Users", ["windows_sid"])

    op.create_table(
        "Roles",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(128), nullable=False, unique=True),
        sa.Column("description", sa.String(512), nullable=True),
    )

    op.create_table(
        "UserRoles",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("Users.id"), nullable=False),
        sa.Column("role_id", sa.Integer(), sa.ForeignKey("Roles.id"), nullable=False),
        sa.UniqueConstraint("user_id", "role_id", name="uq_user_role"),
    )

    op.create_table(
        "Permissions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("role_id", sa.Integer(), sa.ForeignKey("Roles.id"), nullable=False),
        sa.Column("resource", sa.String(256), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("max_classification", sa.String(32), nullable=False),
    )

    op.create_table(
        "Documents",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("title", sa.String(1024), nullable=False),
        sa.Column("source_type", sa.String(32), nullable=False),
        sa.Column("source_locator", sa.String(2048), nullable=False),
        sa.Column("mime_type", sa.String(255), nullable=True),
        sa.Column("classification", sa.String(32), nullable=False),
        sa.Column("content_hash", sa.String(128), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("embedding_model_version", sa.String(128), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=_UTC_NOW),
        sa.Column("modified_at", sa.DateTime(), nullable=False, server_default=_UTC_NOW),
        sa.Column("indexed_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_documents_content_hash", "Documents", ["content_hash"])
    op.create_index("ix_documents_classification", "Documents", ["classification"])
    op.create_index("ix_documents_source_type", "Documents", ["source_type"])
    op.create_index("ix_documents_status", "Documents", ["status"])

    op.create_table(
        "DocumentVersions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("document_id", sa.Integer(), sa.ForeignKey("Documents.id"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(128), nullable=False),
        sa.Column("change_reason", sa.String(512), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=_UTC_NOW),
    )

    op.create_table(
        "Chunks",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("document_id", sa.Integer(), sa.ForeignKey("Documents.id"), nullable=False),
        sa.Column("section_name", sa.String(512), nullable=True),
        sa.Column("page_number", sa.Integer(), nullable=True),
        sa.Column("heading_path", sa.String(2048), nullable=True),
        sa.Column("hierarchy_level", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("parent_chunk_id", sa.String(64), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("classification", sa.String(32), nullable=False),
        sa.Column("content_hash", sa.String(128), nullable=True),
        sa.Column("embedding_model_version", sa.String(128), nullable=True),
        sa.Column("embedding_status", sa.String(32), nullable=False, server_default="Pending"),
    )
    op.create_index("ix_chunks_document_id", "Chunks", ["document_id"])
    op.create_index("ix_chunks_classification", "Chunks", ["classification"])

    op.create_table(
        "ChunkACL",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("chunk_id", sa.String(64), sa.ForeignKey("Chunks.id"), nullable=False),
        sa.Column("role_id", sa.Integer(), sa.ForeignKey("Roles.id"), nullable=False),
        sa.UniqueConstraint("chunk_id", "role_id", name="uq_chunk_role"),
    )

    op.create_table(
        "FolderSources",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("path", sa.String(2048), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("crawl_frequency", sa.String(64), nullable=True),
        sa.Column("last_crawled_at", sa.DateTime(), nullable=True),
    )

    op.create_table(
        "WebsiteSources",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("base_url", sa.String(2048), nullable=False),
        sa.Column("allowed_depth", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("crawl_frequency", sa.String(64), nullable=True),
        sa.Column("last_crawled_at", sa.DateTime(), nullable=True),
    )

    op.create_table(
        "CrawlJobs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("start_time", sa.DateTime(), nullable=True),
        sa.Column("end_time", sa.DateTime(), nullable=True),
        sa.Column("discovered_urls_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_log", sa.Text(), nullable=True),
    )

    op.create_table(
        "ProcessingJobs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("document_id", sa.Integer(), sa.ForeignKey("Documents.id"), nullable=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("stage", sa.String(64), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("error_log", sa.Text(), nullable=True),
    )

    op.create_table(
        "AuditLog",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("Users.id"), nullable=True),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("resource_type", sa.String(64), nullable=False),
        sa.Column("resource_id", sa.String(128), nullable=True),
        sa.Column("timestamp", sa.DateTime(), nullable=False, server_default=_UTC_NOW),
        sa.Column("details", sa.Text(), nullable=True),
        sa.Column("ip_address", sa.String(64), nullable=True),
    )
    op.create_index("ix_audit_user_id", "AuditLog", ["user_id"])
    op.create_index("ix_audit_action", "AuditLog", ["action"])
    op.create_index("ix_audit_timestamp", "AuditLog", ["timestamp"])


def downgrade() -> None:
    op.drop_table("AuditLog")
    op.drop_table("ProcessingJobs")
    op.drop_table("CrawlJobs")
    op.drop_table("WebsiteSources")
    op.drop_table("FolderSources")
    op.drop_table("ChunkACL")
    op.drop_table("Chunks")
    op.drop_table("DocumentVersions")
    op.drop_table("Documents")
    op.drop_table("Permissions")
    op.drop_table("UserRoles")
    op.drop_table("Roles")
    op.drop_table("Users")
