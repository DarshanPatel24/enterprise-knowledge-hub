"""Idempotent seed of default roles and permissions.

Creates three baseline roles (Admin, Analyst, Viewer) with a classification
ceiling per role. Safe to run multiple times: existing roles/permissions are
not duplicated.

Usage (from backend/):
    python -m scripts.seed_roles
"""

from __future__ import annotations

import sys
from pathlib import Path

# Allow running as a script from the backend directory.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.logger import configure_logging, get_logger  # noqa: E402
from app.data.sql.connection import session_scope  # noqa: E402
from app.data.sql.models import PermissionModel, RoleModel  # noqa: E402
from app.domain import Classification  # noqa: E402

logger = get_logger(__name__)

# Role name -> (description, classification ceiling)
DEFAULT_ROLES: dict[str, tuple[str, Classification]] = {
    "admin": ("Full administrative access", Classification.RESTRICTED),
    "Analyst": ("Confidential knowledge access", Classification.CONFIDENTIAL),
    "Viewer": ("Internal knowledge access", Classification.INTERNAL),
}


def seed_roles() -> None:
    """Create default roles and a baseline read permission for each."""
    with session_scope() as session:
        for name, (description, ceiling) in DEFAULT_ROLES.items():
            role = session.query(RoleModel).filter_by(name=name).one_or_none()
            if role is None:
                role = RoleModel(name=name, description=description)
                session.add(role)
                session.flush()
                logger.info("role_created", role=name)

            existing_perm = (
                session.query(PermissionModel)
                .filter_by(role_id=role.id, resource="document:*", action="READ")
                .one_or_none()
            )
            if existing_perm is None:
                session.add(
                    PermissionModel(
                        role_id=role.id,
                        resource="document:*",
                        action="READ",
                        max_classification=ceiling.value,
                    )
                )
                logger.info("permission_created", role=name, ceiling=ceiling.value)


if __name__ == "__main__":
    configure_logging()
    seed_roles()
    logger.info("seed_roles_complete")
