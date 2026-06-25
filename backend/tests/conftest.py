"""Shared pytest fixtures and in-memory fakes.

External systems (SQL Server, Qdrant) are replaced with lightweight fakes so
unit tests are fast, deterministic, and require no running infrastructure.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.domain import Classification
from app.domain.role import Permission, Role
from app.domain.user import User


class FakeUserRepository:
    """In-memory user repository fake."""

    def __init__(self, users: dict[int, User]) -> None:
        self._users = users

    def get_by_id(self, user_id: int) -> User | None:
        return self._users.get(user_id)


class FakeRoleRepository:
    """In-memory role repository fake."""

    def __init__(self, roles_by_user: dict[int, list[Role]]) -> None:
        self._roles_by_user = roles_by_user

    def get_roles_for_user(self, user_id: int) -> list[Role]:
        return self._roles_by_user.get(user_id, [])


def _role(name: str, ceiling: Classification, role_id: int) -> Role:
    return Role(
        id=role_id,
        name=name,
        description=None,
        permissions=(
            Permission(
                id=role_id,
                role_id=role_id,
                resource="document:*",
                action="READ",
                max_classification=ceiling,
            ),
        ),
    )


@pytest.fixture
def admin_role() -> Role:
    """Admin role with Restricted ceiling."""
    return _role("Admin", Classification.RESTRICTED, role_id=1)


@pytest.fixture
def viewer_role() -> Role:
    """Viewer role with Internal ceiling."""
    return _role("Viewer", Classification.INTERNAL, role_id=3)


@pytest.fixture
def active_user() -> User:
    """An active user with id 1."""
    return User(
        id=1,
        username="alice",
        email="alice@example.com",
        windows_sid="S-1-5-21-1",
        is_active=True,
        created_at=datetime.now(UTC),
    )


@pytest.fixture
def inactive_user() -> User:
    """An inactive user with id 2."""
    return User(
        id=2,
        username="bob",
        email=None,
        windows_sid="S-1-5-21-2",
        is_active=False,
        created_at=datetime.now(UTC),
    )
