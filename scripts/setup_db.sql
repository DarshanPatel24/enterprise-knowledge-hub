/*
 Enterprise Knowledge Hub - SQL Server Schema (System of Record)

 Reference schema for environments where Alembic autogenerate is not used.
 Idempotent: each object is created only if it does not already exist.
 Run against the target database (for example EnterpriseKnowledgeHub).

 Security notes:
   - All application access must use parameterized queries.
   - Grant the application a least-privilege login (db_datareader/db_datawriter).
   - Full-text catalog supports BM25-style lexical retrieval in Sprint 4.
*/

SET NOCOUNT ON;
GO

IF OBJECT_ID(N'dbo.Users', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.Users (
        id              INT IDENTITY(1,1) PRIMARY KEY,
        username        NVARCHAR(256) NOT NULL UNIQUE,
        email           NVARCHAR(320) NULL,
        windows_sid     NVARCHAR(256) NULL,
        is_active       BIT NOT NULL CONSTRAINT DF_Users_is_active DEFAULT(1),
        created_at      DATETIME2 NOT NULL CONSTRAINT DF_Users_created_at DEFAULT SYSUTCDATETIME()
    );
    CREATE INDEX ix_users_windows_sid ON dbo.Users(windows_sid);
END
GO

IF OBJECT_ID(N'dbo.Roles', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.Roles (
        id              INT IDENTITY(1,1) PRIMARY KEY,
        name            NVARCHAR(128) NOT NULL UNIQUE,
        description     NVARCHAR(512) NULL
    );
END
GO

IF OBJECT_ID(N'dbo.UserRoles', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.UserRoles (
        id              INT IDENTITY(1,1) PRIMARY KEY,
        user_id         INT NOT NULL REFERENCES dbo.Users(id),
        role_id         INT NOT NULL REFERENCES dbo.Roles(id),
        CONSTRAINT uq_user_role UNIQUE (user_id, role_id)
    );
END
GO

IF OBJECT_ID(N'dbo.Permissions', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.Permissions (
        id                  INT IDENTITY(1,1) PRIMARY KEY,
        role_id             INT NOT NULL REFERENCES dbo.Roles(id),
        resource            NVARCHAR(256) NOT NULL,
        action              NVARCHAR(64) NOT NULL,
        max_classification  NVARCHAR(32) NOT NULL
    );
END
GO

IF OBJECT_ID(N'dbo.Documents', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.Documents (
        id                      INT IDENTITY(1,1) PRIMARY KEY,
        title                   NVARCHAR(1024) NOT NULL,
        source_type             NVARCHAR(32) NOT NULL,
        source_locator          NVARCHAR(2048) NOT NULL,
        mime_type               NVARCHAR(255) NULL,
        classification          NVARCHAR(32) NOT NULL,
        content_hash            NVARCHAR(128) NOT NULL,
        status                  NVARCHAR(32) NOT NULL,
        embedding_model_version NVARCHAR(128) NULL,
        created_at              DATETIME2 NOT NULL CONSTRAINT DF_Documents_created_at DEFAULT SYSUTCDATETIME(),
        modified_at             DATETIME2 NOT NULL CONSTRAINT DF_Documents_modified_at DEFAULT SYSUTCDATETIME(),
        indexed_at              DATETIME2 NULL
    );
    CREATE INDEX ix_documents_classification ON dbo.Documents(classification);
    CREATE INDEX ix_documents_source_type ON dbo.Documents(source_type);
    CREATE INDEX ix_documents_status ON dbo.Documents(status);
    CREATE INDEX ix_documents_content_hash ON dbo.Documents(content_hash);
END
GO

IF OBJECT_ID(N'dbo.DocumentVersions', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.DocumentVersions (
        id              INT IDENTITY(1,1) PRIMARY KEY,
        document_id     INT NOT NULL REFERENCES dbo.Documents(id),
        version         INT NOT NULL,
        content_hash    NVARCHAR(128) NOT NULL,
        change_reason   NVARCHAR(512) NULL,
        created_at      DATETIME2 NOT NULL CONSTRAINT DF_DocVer_created_at DEFAULT SYSUTCDATETIME()
    );
END
GO

IF OBJECT_ID(N'dbo.Chunks', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.Chunks (
        id                      NVARCHAR(64) NOT NULL PRIMARY KEY,
        document_id             INT NOT NULL REFERENCES dbo.Documents(id),
        section_name            NVARCHAR(512) NULL,
        page_number             INT NULL,
        heading_path            NVARCHAR(2048) NULL,
        hierarchy_level         INT NOT NULL CONSTRAINT DF_Chunks_hier DEFAULT(0),
        parent_chunk_id         NVARCHAR(64) NULL,
        content                 NVARCHAR(MAX) NOT NULL,
        token_count             INT NOT NULL CONSTRAINT DF_Chunks_tokens DEFAULT(0),
        classification          NVARCHAR(32) NOT NULL,
        content_hash            NVARCHAR(128) NULL,
        embedding_model_version NVARCHAR(128) NULL,
        embedding_status        NVARCHAR(32) NOT NULL CONSTRAINT DF_Chunks_embstatus DEFAULT('Pending')
    );
    CREATE INDEX ix_chunks_document_id ON dbo.Chunks(document_id);
    CREATE INDEX ix_chunks_classification ON dbo.Chunks(classification);
END
GO

IF OBJECT_ID(N'dbo.ChunkACL', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.ChunkACL (
        id          INT IDENTITY(1,1) PRIMARY KEY,
        chunk_id    NVARCHAR(64) NOT NULL REFERENCES dbo.Chunks(id),
        role_id     INT NOT NULL REFERENCES dbo.Roles(id),
        CONSTRAINT uq_chunk_role UNIQUE (chunk_id, role_id)
    );
END
GO

IF OBJECT_ID(N'dbo.FolderSources', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.FolderSources (
        id              INT IDENTITY(1,1) PRIMARY KEY,
        path            NVARCHAR(2048) NOT NULL,
        enabled         BIT NOT NULL CONSTRAINT DF_FolderSrc_enabled DEFAULT(1),
        crawl_frequency NVARCHAR(64) NULL,
        last_crawled_at DATETIME2 NULL
    );
END
GO

IF OBJECT_ID(N'dbo.WebsiteSources', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.WebsiteSources (
        id              INT IDENTITY(1,1) PRIMARY KEY,
        base_url        NVARCHAR(2048) NOT NULL,
        allowed_depth   INT NOT NULL CONSTRAINT DF_WebSrc_depth DEFAULT(2),
        enabled         BIT NOT NULL CONSTRAINT DF_WebSrc_enabled DEFAULT(1),
        crawl_frequency NVARCHAR(64) NULL,
        last_crawled_at DATETIME2 NULL
    );
END
GO

IF OBJECT_ID(N'dbo.CrawlJobs', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.CrawlJobs (
        id                      INT IDENTITY(1,1) PRIMARY KEY,
        source_id               INT NOT NULL,
        status                  NVARCHAR(32) NOT NULL,
        start_time              DATETIME2 NULL,
        end_time                DATETIME2 NULL,
        discovered_urls_count   INT NOT NULL CONSTRAINT DF_CrawlJobs_count DEFAULT(0),
        error_log               NVARCHAR(MAX) NULL
    );
END
GO

IF OBJECT_ID(N'dbo.ProcessingJobs', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.ProcessingJobs (
        id              INT IDENTITY(1,1) PRIMARY KEY,
        document_id     INT NULL REFERENCES dbo.Documents(id),
        status          NVARCHAR(32) NOT NULL,
        stage           NVARCHAR(64) NULL,
        started_at      DATETIME2 NULL,
        completed_at    DATETIME2 NULL,
        error_log       NVARCHAR(MAX) NULL
    );
END
GO

IF OBJECT_ID(N'dbo.AuditLog', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.AuditLog (
        id              INT IDENTITY(1,1) PRIMARY KEY,
        user_id         INT NULL REFERENCES dbo.Users(id),
        action          NVARCHAR(32) NOT NULL,
        resource_type   NVARCHAR(64) NOT NULL,
        resource_id     NVARCHAR(128) NULL,
        timestamp       DATETIME2 NOT NULL CONSTRAINT DF_Audit_ts DEFAULT SYSUTCDATETIME(),
        details         NVARCHAR(MAX) NULL,
        ip_address      NVARCHAR(64) NULL
    );
    CREATE INDEX ix_audit_user_id ON dbo.AuditLog(user_id);
    CREATE INDEX ix_audit_action ON dbo.AuditLog(action);
    CREATE INDEX ix_audit_timestamp ON dbo.AuditLog(timestamp);
END
GO

/*
 Full-text catalog and index on Chunks.content for BM25-style retrieval.
 Requires the SQL Server Full-Text Search feature to be installed.
*/
IF NOT EXISTS (SELECT 1 FROM sys.fulltext_catalogs WHERE name = N'ft_chunks_catalog')
BEGIN
    CREATE FULLTEXT CATALOG ft_chunks_catalog AS DEFAULT;
END
GO

IF NOT EXISTS (
    SELECT 1 FROM sys.fulltext_indexes
    WHERE object_id = OBJECT_ID(N'dbo.Chunks')
)
BEGIN
    -- Resolve the primary-key index name dynamically; the auto-generated
    -- constraint name (PK__Chunks__...) differs on every server, so it must
    -- not be hardcoded.
    DECLARE @pk_index NVARCHAR(256);
    SELECT @pk_index = i.name
    FROM   sys.indexes AS i
    WHERE  i.object_id = OBJECT_ID(N'dbo.Chunks')
      AND  i.is_primary_key = 1;

    IF @pk_index IS NOT NULL
    BEGIN
        DECLARE @fts_sql NVARCHAR(MAX) =
            N'CREATE FULLTEXT INDEX ON dbo.Chunks(content) '
            + N'KEY INDEX ' + QUOTENAME(@pk_index)
            + N' ON ft_chunks_catalog WITH CHANGE_TRACKING AUTO;';
        EXEC sp_executesql @fts_sql;
    END
END
GO
