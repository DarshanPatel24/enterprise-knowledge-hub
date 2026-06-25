"""User repository: persistence operations for users.

Returns pure domain entities, keeping ORM details inside the data layer.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.data.sql.models import RoleModel, UserModel, UserRoleModel
from app.domain.user import User


class UserRepository:
    """Read/write access to user records."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_id(self, user_id: int) -> User | None:
        """Return a user by primary key, or None."""
        model = self._session.get(UserModel, user_id)
        return self._to_domain(model) if model else None

    def get_by_windows_sid(self, windows_sid: str) -> User | None:
        """Return a user by Windows SID, or None."""
        stmt = select(UserModel).where(UserModel.windows_sid == windows_sid)
        model = self._session.execute(stmt).scalar_one_or_none()
        return self._to_domain(model) if model else None

    def get_by_username(self, username: str) -> User | None:
        """Return a user by username, or None."""
        stmt = select(UserModel).where(UserModel.username == username)
        model = self._session.execute(stmt).scalar_one_or_none()
        return self._to_domain(model) if model else None

    def list_all(self) -> list[User]:
        """Return all users."""
        models = self._session.execute(select(UserModel)).scalars().all()
        return [self._to_domain(m) for m in models]

    def create(
        self,
        username: str,
        email: str,
        windows_sid: str,
    ) -> User:
        """Create a new active user and return the domain entity."""
        model = UserModel(
            username=username,
            email=email,
            windows_sid=windows_sid,
            is_active=True,
            created_at=datetime.now(UTC),
        )
        self._session.add(model)
        self._session.flush()
        return self._to_domain(model)

    def set_active(self, user_id: int, is_active: bool) -> None:
        """Activate or deactivate a user account."""
        model = self._session.get(UserModel, user_id)
        if model is not None:
            model.is_active = is_active
            self._session.flush()

    def _role_names(self, user_id: int) -> tuple[str, ...]:
        stmt = (
            select(RoleModel.name)
            .join(UserRoleModel, UserRoleModel.role_id == RoleModel.id)
            .where(UserRoleModel.user_id == user_id)
        )
        return tuple(self._session.execute(stmt).scalars().all())

    def _to_domain(self, model: UserModel) -> User:
        return User(
            id=model.id,
            username=model.username,
            email=model.email,
            windows_sid=model.windows_sid,
            is_active=model.is_active,
            created_at=model.created_at,
            role_names=self._role_names(model.id),
        )
