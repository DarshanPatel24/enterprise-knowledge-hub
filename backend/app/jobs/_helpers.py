"""Shared helpers for the jobs layer."""

from __future__ import annotations

from app.domain import Classification
from app.repositories.role_repository import RoleRepository
from app.services.security.rbac_service import RBACService


def acl_for_classification(
    classification: Classification, role_repo: RoleRepository
) -> tuple[tuple[str, ...], tuple[int, ...]]:
    """Return role names and ids permitted to access a classification."""
    rbac = RBACService(user_repository=None, role_repository=role_repo)  # type: ignore[arg-type]
    names: list[str] = []
    ids: list[int] = []
    for role in role_repo.list_all():
        if rbac.can_access_classification([role], classification):
            names.append(role.name)
            ids.append(role.id)
    return tuple(names), tuple(ids)
