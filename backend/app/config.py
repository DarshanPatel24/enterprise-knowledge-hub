"""Application configuration via Pydantic settings.

Loads from environment variables (and an optional .env file). All runtime
configuration flows through `get_settings()` to keep the rest of the code
free of direct environment access.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Strongly-typed application settings."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "Enterprise Knowledge Hub"
    app_env: str = "development"
    log_level: str = "INFO"
    api_host: str = "0.0.0.0"  # noqa: S104 - local-first server binds all interfaces by design
    api_port: int = 8000

    # SQL Server
    sql_server: str = "localhost"
    sql_database: str = "EnterpriseKnowledgeHub"
    sql_driver: str = "ODBC Driver 18 for SQL Server"
    sql_trusted_connection: str = "yes"
    sql_user: str = ""
    sql_password: str = ""
    sql_encrypt: str = "yes"
    sql_trust_server_certificate: str = "yes"

    # Qdrant
    qdrant_host: str = "localhost"
    qdrant_port: int = 6333
    qdrant_collection: str = "enterprise_chunks"

    # Embeddings
    embedding_model: str = "BAAI/bge-m3"
    embedding_dim: int = 1024
    embedding_batch_size: int = 32
    embedding_cache_dir: str = "./models"
    embedding_use_fp16: bool = False

    # Ingestion
    default_document_classification: str = "Internal"
    max_tokens_per_chunk: int = 512
    ingestion_temp_dir: str = "./data/uploads"

    # Web crawler
    crawler_timeout_ms: int = 30000
    crawler_rate_limit_seconds: float = 0.5
    crawler_max_depth: int = 3
    crawler_max_pages_per_run: int = 500
    crawler_user_agent: str = "EnterpriseKnowledgeHub/1.0"
    # JavaScript-rendered (SPA) documentation portals render their content
    # after the initial load. The crawler waits up to this long for the page
    # body to become non-trivial (and stop showing a "Loading..." placeholder)
    # before capturing the HTML. Set to 0 to disable the render wait.
    crawler_render_wait_ms: int = 15000

    # Retry / resilience
    max_retry_attempts: int = 3
    retry_base_delay_seconds: float = 1.0

    # Scheduler and background operations
    # Disabled by default: ingestion is run out-of-band via scripts/ingest.py,
    # the API process serves anonymous chat only.
    scheduler_enabled: bool = False
    file_monitor_debounce_seconds: float = 1.0
    file_monitor_poll_seconds: float = 5.0
    website_recrawl_hour: int = 2
    reconciliation_hour: int = 3
    cleanup_hour: int = 4
    cleanup_retention_days: int = 90

    # Retrieval
    retrieval_dense_limit: int = 50
    retrieval_bm25_limit: int = 50
    retrieval_rrf_k: int = 60
    reranker_model: str = ""
    reranker_top_n: int = 5
    context_max_tokens: int = 3000
    ollama_timeout_seconds: int = 120

    # Ollama
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5vl"
    ollama_vision_model: str = "qwen2.5vl"
    # How long Ollama keeps a model resident after a request (e.g. "30m",
    # "-1" to keep loaded indefinitely). Avoids costly model reloads between
    # requests, the dominant source of chat latency on shared hardware.
    ollama_keep_alive: str = "-1"

    # LLM generation options applied to every Ollama request. A low temperature
    # keeps answers factual and grounded for enterprise RAG.
    llm_temperature: float | None = 0.8
    llm_top_p: float | None = 0.9
    llm_top_k: int | None = 40
    llm_num_predict: int | None = 2048
    llm_repeat_penalty: float | None = 1.1
    llm_seed: int | None = -1

    @field_validator(
        "llm_temperature",
        "llm_top_p",
        "llm_top_k",
        "llm_num_predict",
        "llm_repeat_penalty",
        "llm_seed",
        mode="before",
    )
    @classmethod
    def _empty_str_to_none(cls, v: object) -> object:
        if v == "":
            return None
        return v

    # CORS
    cors_allow_origins: str = "http://localhost:8501"

    @property
    def cors_origins_list(self) -> list[str]:
        """Return CORS origins as a list."""
        return [o.strip() for o in self.cors_allow_origins.split(",") if o.strip()]

    @property
    def sqlalchemy_url(self) -> str:
        """Build a SQLAlchemy connection URL for SQL Server via pyodbc.

        Uses Windows integrated authentication when ``sql_trusted_connection`` is
        ``yes``; otherwise falls back to SQL Server authentication using
        ``sql_user`` and ``sql_password``.
        """
        from urllib.parse import quote_plus

        odbc_parts = [
            f"DRIVER={{{self.sql_driver}}}",
            f"SERVER={self.sql_server}",
            f"DATABASE={self.sql_database}",
            f"Encrypt={self.sql_encrypt}",
            f"TrustServerCertificate={self.sql_trust_server_certificate}",
        ]
        if self.sql_trusted_connection.lower() == "yes":
            odbc_parts.append("Trusted_Connection=yes")
        else:
            if not self.sql_user or not self.sql_password:
                raise ValueError(
                    "SQL authentication requires both SQL_USER and SQL_PASSWORD "
                    "when SQL_TRUSTED_CONNECTION is not 'yes'."
                )
            odbc_parts.append(f"UID={self.sql_user}")
            odbc_parts.append(f"PWD={self.sql_password}")
        odbc_str = ";".join(odbc_parts)
        return f"mssql+pyodbc:///?odbc_connect={quote_plus(odbc_str)}"


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
