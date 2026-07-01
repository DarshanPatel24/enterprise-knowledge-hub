"""Alembic migration environment.

Resolves the SQLAlchemy URL from application settings (so Windows integrated
auth and the configured driver are reused) and targets the ORM metadata.
"""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from app.config import get_settings
from app.data.sql.models import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# The configured URL is an ODBC connect string containing percent-encoded
# characters. Use it directly rather than via ``set_main_option``, whose
# configparser interpolation would otherwise fail on the literal ``%`` escapes.
_DB_URL = get_settings().sqlalchemy_url

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    context.configure(
        url=_DB_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    The connection is set to AUTOCOMMIT so that DDL statements that SQL Server
    forbids inside user transactions (e.g. CREATE FULLTEXT INDEX) can be
    executed directly from migration files without special wrappers.
    Each migration is therefore not rolled back on failure; re-running
    ``alembic upgrade head`` after fixing the problem is the recovery path.
    """
    connectable = create_engine(
        _DB_URL,
        poolclass=pool.NullPool,
        execution_options={"isolation_level": "AUTOCOMMIT"},
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
