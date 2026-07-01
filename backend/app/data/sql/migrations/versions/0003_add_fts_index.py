"""Add full-text catalog and index on dbo.Chunks(content) for BM25 retrieval.

SQL Server Full-Text Search must be installed on the instance for this
migration to succeed.  If the feature is absent the migration will fail with
a clear error so operators know to install the feature before continuing.

Revision ID: 0003_add_fts_index
Revises: 0002_add_failed_events
Create Date: 2026-06-29

"""

from __future__ import annotations

from alembic import op
from sqlalchemy import text

revision = "0003_add_fts_index"
down_revision = "0002_add_failed_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # env.py runs migrations in AUTOCOMMIT mode, so CREATE FULLTEXT CATALOG
    # and CREATE FULLTEXT INDEX (which SQL Server forbids inside user
    # transactions) work here with plain op.execute() calls.
    op.execute(
        text(
            """
            IF NOT EXISTS (
                SELECT 1 FROM sys.fulltext_catalogs
                WHERE name = N'ft_chunks_catalog'
            )
            BEGIN
                CREATE FULLTEXT CATALOG ft_chunks_catalog AS DEFAULT;
            END
            """
        )
    )
    op.execute(
        text(
            """
            IF NOT EXISTS (
                SELECT 1 FROM sys.fulltext_indexes
                WHERE object_id = OBJECT_ID(N'dbo.Chunks')
            )
            BEGIN
                DECLARE @pk_index NVARCHAR(256);
                SELECT @pk_index = i.name
                FROM   sys.indexes AS i
                WHERE  i.object_id = OBJECT_ID(N'dbo.Chunks')
                  AND  i.is_primary_key = 1;

                IF @pk_index IS NOT NULL
                BEGIN
                    DECLARE @sql NVARCHAR(MAX) =
                        N'CREATE FULLTEXT INDEX ON dbo.Chunks(content) '
                        + N'KEY INDEX ' + QUOTENAME(@pk_index)
                        + N' ON ft_chunks_catalog WITH CHANGE_TRACKING AUTO;';
                    EXEC sp_executesql @sql;
                END
            END
            """
        )
    )


def downgrade() -> None:
    op.execute(
        text(
            """
            IF EXISTS (
                SELECT 1 FROM sys.fulltext_indexes
                WHERE object_id = OBJECT_ID(N'dbo.Chunks')
            )
            BEGIN
                DROP FULLTEXT INDEX ON dbo.Chunks;
            END
            """
        )
    )
    op.execute(
        text(
            """
            IF EXISTS (
                SELECT 1 FROM sys.fulltext_catalogs
                WHERE name = N'ft_chunks_catalog'
            )
            BEGIN
                DROP FULLTEXT CATALOG ft_chunks_catalog;
            END
            """
        )
    )
