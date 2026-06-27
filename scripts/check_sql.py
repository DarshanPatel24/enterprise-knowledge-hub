"""Verify SQL Server is reachable at the server level.

Connects to the ``master`` database using the application's own settings and
runs ``SELECT 1``. This validates that the server is reachable and the
credentials are valid WITHOUT requiring the application database to exist yet
(it is created later, by ``scripts.ensure_db``). Used by the deployment
tooling's Phase 3 configuration check.

Prints ``SQL_OK`` and exits 0 on success; prints the error and exits non-zero
on failure.

Usage (from the repo root, with the backend on the path):
    $env:PYTHONPATH = "backend"
    python -m scripts.check_sql
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, text  # noqa: E402

from scripts.ensure_db import _master_url  # noqa: E402


def main() -> int:
    try:
        engine = create_engine(_master_url())
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        finally:
            engine.dispose()
    except Exception as exc:  # noqa: BLE001 - surface any failure to the caller
        print(f"SQL_FAILED: {exc}", flush=True)
        return 1
    print("SQL_OK", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
