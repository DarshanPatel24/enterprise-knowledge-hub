"""Idempotent bootstrap of the first administrator account.

Solves the admin chicken-and-egg problem: the admin API can only be used by an
existing admin, so the very first admin must be provisioned out of band. This
script creates (or reuses) a user and grants it the ``admin`` role directly in
the system of record. Safe to run multiple times.

Prerequisites:
    Run ``seed_roles`` first so the ``admin`` role exists.

Usage (from the repository root, with backend on the path):
    $env:PYTHONPATH="backend"
    .\backend\.venv\Scripts\python.exe -m scripts.seed_admin [USERNAME]

The username is resolved in this order: the first CLI argument, the
``ADMIN_USERNAME`` environment variable, then the current OS user. An optional
``ADMIN_WINDOWS_SID`` environment variable sets the Windows SID for SSO mapping.
"""

from __future__ import annotations

import getpass
import os
import sys
from pathlib import Path

# Allow running as a script from the backend directory.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.logger import configure_logging, get_logger  # noqa: E402
from app.data.sql.connection import session_scope  # noqa: E402
from app.data.sql.models import RoleModel, UserModel, UserRoleModel  # noqa: E402

logger = get_logger(__name__)

_ADMIN_ROLE_NAME = "admin"


def _resolve_username() -> str:
    if len(sys.argv) > 1 and sys.argv[1].strip():
        return sys.argv[1].strip()
    env_user = os.environ.get("ADMIN_USERNAME", "").strip()
    if env_user:
        return env_user
    return getpass.getuser()


def seed_admin(username: str) -> None:
    """Create the user if needed and grant it the admin role (idempotent)."""
    windows_sid = os.environ.get("ADMIN_WINDOWS_SID", "").strip() or None

    with session_scope() as session:
        admin_role = (
            session.query(RoleModel).filter_by(name=_ADMIN_ROLE_NAME).one_or_none()
        )
        if admin_role is None:
            raise SystemExit(
                "The 'admin' role does not exist. Run `python -m scripts.seed_roles` "
                "first, then re-run this script."
            )

        user = session.query(UserModel).filter_by(username=username).one_or_none()
        if user is None:
            user = UserModel(
                username=username,
                email=None,
                windows_sid=windows_sid,
                is_active=True,
            )
            session.add(user)
            session.flush()
            logger.info("admin_user_created", username=username)
        else:
            if windows_sid and not user.windows_sid:
                user.windows_sid = windows_sid
            if not user.is_active:
                user.is_active = True
            logger.info("admin_user_exists", username=username)

        existing = (
            session.query(UserRoleModel)
            .filter_by(user_id=user.id, role_id=admin_role.id)
            .one_or_none()
        )
        if existing is None:
            session.add(UserRoleModel(user_id=user.id, role_id=admin_role.id))
            logger.info("admin_role_granted", username=username)
        else:
            logger.info("admin_role_already_granted", username=username)


if __name__ == "__main__":
    configure_logging()
    resolved = _resolve_username()
    seed_admin(resolved)
    logger.info("seed_admin_complete", username=resolved)
