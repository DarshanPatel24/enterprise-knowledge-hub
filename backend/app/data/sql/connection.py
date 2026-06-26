"""SQL Server connection and session management.

Provides a synchronous SQLAlchemy engine and session factory. pyodbc with the
Microsoft ODBC driver is used so Windows integrated authentication works on
the deployment VM without storing credentials.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.core.exceptions import AppError, InfrastructureError, RepositoryError
from app.core.logger import get_logger

logger = get_logger(__name__)

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def init_engine(settings: Settings | None = None) -> Engine:
    """Initialize (once) and return the global SQLAlchemy engine."""
    global _engine, _session_factory
    if _engine is None:
        settings = settings or get_settings()
        _engine = create_engine(
            settings.sqlalchemy_url,
            pool_pre_ping=True,
            pool_size=10,
            max_overflow=20,
            future=True,
        )
        _session_factory = sessionmaker(bind=_engine, expire_on_commit=False, future=True)
        logger.info("sql_engine_initialized", database=settings.sql_database)
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Return the session factory, initializing the engine if needed."""
    if _session_factory is None:
        init_engine()
    assert _session_factory is not None
    return _session_factory


@contextmanager
def session_scope() -> Iterator[Session]:
    """Provide a transactional scope around a series of operations."""
    factory = get_session_factory()
    session = factory()
    try:
        yield session
        session.commit()
    except AppError:
        # Already a typed domain error; roll back and re-raise unchanged.
        session.rollback()
        raise
    except Exception as exc:
        session.rollback()
        raise RepositoryError(
            "Database operation failed", details=str(exc)
        ) from exc
    finally:
        session.close()


def check_connectivity() -> bool:
    """Return True if a trivial query succeeds against SQL Server."""
    try:
        engine = init_engine()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception as exc:  # noqa: BLE001 - surfaced as health status
        logger.warning("sql_connectivity_failed", error=str(exc))
        raise InfrastructureError("SQL Server connectivity check failed", details=str(exc)) from exc


def dispose_engine() -> None:
    """Dispose of the engine and reset module state (used on shutdown)."""
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
        _engine = None
        _session_factory = None
        logger.info("sql_engine_disposed")
