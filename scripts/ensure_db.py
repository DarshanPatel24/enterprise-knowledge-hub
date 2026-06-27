"""Ensure the configured SQL Server database exists.

Connects to the server's ``master`` database using the application's own
settings and creates the target database (``SQL_DATABASE``) if it is not
present. This automates step 3 of the deployment guide, which previously had
to be done by hand in SSMS before migrations could run.

Idempotent: prints ``DATABASE_EXISTS`` when the database is already there and
``DATABASE_CREATED`` when it had to create it. Exits non-zero if the server
cannot be reached or the database name is invalid.

Usage (from the repo root, with the backend on the path):
    $env:PYTHONPATH = "backend"
    python -m scripts.ensure_db
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib.parse import quote_plus

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, text  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.core.logger import get_logger  # noqa: E402

logger = get_logger(__name__)

# SQL Server identifiers: letters, digits, underscores; must not start with a
# digit. We bracket-quote in the DDL as well, but validate up front so a
# malformed configuration value can never reach the server.
_VALID_DB_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _master_url() -> str:
    """Build a SQLAlchemy URL that connects to ``master`` (server-level)."""
    settings = get_settings()
    odbc_parts = [
        f"DRIVER={{{settings.sql_driver}}}",
        f"SERVER={settings.sql_server}",
        "DATABASE=master",
        f"Encrypt={settings.sql_encrypt}",
        f"TrustServerCertificate={settings.sql_trust_server_certificate}",
    ]
    if settings.sql_trusted_connection.lower() == "yes":
        odbc_parts.append("Trusted_Connection=yes")
    else:
        if not settings.sql_user or not settings.sql_password:
            raise ValueError(
                "SQL authentication requires both SQL_USER and SQL_PASSWORD "
                "when SQL_TRUSTED_CONNECTION is not 'yes'."
            )
        odbc_parts.append(f"UID={settings.sql_user}")
        odbc_parts.append(f"PWD={settings.sql_password}")
    odbc_str = ";".join(odbc_parts)
    return f"mssql+pyodbc:///?odbc_connect={quote_plus(odbc_str)}"


def ensure_database() -> bool:
    """Create the configured database if it does not exist.

    Returns ``True`` if the database was created, ``False`` if it already
    existed.
    """
    settings = get_settings()
    db_name = settings.sql_database
    if not _VALID_DB_NAME.match(db_name):
        raise ValueError(
            f"Refusing to create database with unsafe name: {db_name!r}. "
            "SQL_DATABASE must be a simple identifier."
        )

    # AUTOCOMMIT is required: CREATE DATABASE cannot run inside a transaction.
    engine = create_engine(_master_url(), isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            exists = conn.execute(
                text("SELECT DB_ID(:name)"), {"name": db_name}
            ).scalar()
            if exists is not None:
                logger.info("database_exists", database=db_name)
                print("DATABASE_EXISTS", flush=True)
                return False
            # db_name is validated against _VALID_DB_NAME above; bracket-quote
            # as defence in depth. Identifiers cannot be bound as parameters.
            conn.execute(text(f"CREATE DATABASE [{db_name}]"))
            logger.info("database_created", database=db_name)
            print("DATABASE_CREATED", flush=True)
            return True
    finally:
        engine.dispose()


def main() -> int:
    try:
        ensure_database()
    except Exception as exc:  # noqa: BLE001 - surface any failure to the caller
        logger.error("ensure_db_failed", error=str(exc))
        print(f"ENSURE_DB_FAILED: {exc}", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
