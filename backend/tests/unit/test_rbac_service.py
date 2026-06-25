"""Unit tests for the RBAC service (security boundary).

Covers permission resolution, classification ceilings, and the security
filter that must be applied before retrieval candidate selection.
"""

from __future__ import annotations

import pytest

from app.core.exceptions import SecurityError
from app.domain import Classification
from app.domain.role import Role
from app.domain.user import User
from app.services.security.rbac_service import RBACService
from tests.conftest import FakeRoleRepository, FakeUserRepository


def _build_service(
    user: User | None,
    roles: list[Role],
) -> RBACService:
    users = {user.id: user} if user else {}
    roles_by_user = {user.id: roles} if user else {}
    return RBACService(
        user_repository=FakeUserRepository(users),  # type: ignore[arg-type]
        role_repository=FakeRoleRepository(roles_by_user),  # type: ignore[arg-type]
    )


def test_admin_gets_all_classifications(active_user: User, admin_role: Role) -> None:
    service = _build_service(active_user, [admin_role])

    allowed = service.allowed_classifications([admin_role])

    assert allowed == [
        Classification.PUBLIC,
        Classification.INTERNAL,
        Classification.CONFIDENTIAL,
        Classification.RESTRICTED,
    ]


def test_viewer_limited_to_internal_and_below(viewer_role: Role) -> None:
    service = _build_service(None, [])

    allowed = service.allowed_classifications([viewer_role])

    assert allowed == [Classification.PUBLIC, Classification.INTERNAL]
    assert Classification.CONFIDENTIAL not in allowed
    assert Classification.RESTRICTED not in allowed


def test_viewer_cannot_access_confidential(viewer_role: Role) -> None:
    service = _build_service(None, [])

    assert service.can_access_classification([viewer_role], Classification.INTERNAL) is True
    assert service.can_access_classification([viewer_role], Classification.CONFIDENTIAL) is False


def test_build_retrieval_filter_for_active_user(
    active_user: User, admin_role: Role
) -> None:
    service = _build_service(active_user, [admin_role])

    rf = service.build_retrieval_filter(active_user.id)

    assert rf.role_ids == (admin_role.id,)
    assert "Admin" in rf.role_names
    assert "Restricted" in rf.allowed_classifications


def test_build_retrieval_filter_rejects_unknown_user(active_user: User, admin_role: Role) -> None:
    service = _build_service(active_user, [admin_role])

    with pytest.raises(SecurityError):
        service.build_retrieval_filter(999)


def test_build_retrieval_filter_rejects_inactive_user(inactive_user: User) -> None:
    service = _build_service(inactive_user, [])

    with pytest.raises(SecurityError):
        service.build_retrieval_filter(inactive_user.id)


def test_build_retrieval_filter_rejects_user_without_roles(active_user: User) -> None:
    service = _build_service(active_user, [])

    with pytest.raises(SecurityError):
        service.build_retrieval_filter(active_user.id)
