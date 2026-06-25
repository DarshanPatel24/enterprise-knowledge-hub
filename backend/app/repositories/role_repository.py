"""Role repository: roles and permission resolution."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.data.sql.models import PermissionModel, RoleModel, UserRoleModel
from app.domain import Classification
from app.domain.role import Permission, Role


class RoleRepository:
    """Read access to roles and their permissions."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_name(self, name: str) -> Role | None:
        """Return a role (with permissions) by name, or None."""
        stmt = select(RoleModel).where(RoleModel.name == name)
        model = self._session.execute(stmt).scalar_one_or_none()
        return self._to_domain(model) if model else None

    def list_all(self) -> list[Role]:
        """Return all roles with their permissions."""
        models = self._session.execute(select(RoleModel)).scalars().all()
        return [self._to_domain(m) for m in models]

    def get_roles_for_user(self, user_id: int) -> list[Role]:
        """Return all roles (with permissions) assigned to a user."""
        stmt = (
            select(RoleModel)
            .join(UserRoleModel, UserRoleModel.role_id == RoleModel.id)
            .where(UserRoleModel.user_id == user_id)
        )
        models = self._session.execute(stmt).scalars().all()
        return [self._to_domain(m) for m in models]

    def get_by_id(self, role_id: int) -> Role | None:
        """Return a role by primary key, or None."""
        model = self._session.get(RoleModel, role_id)
        return self._to_domain(model) if model else None

    def assign_role(self, user_id: int, role_id: int) -> None:
        """Assign a role to a user (idempotent — no-op if already assigned)."""
        stmt = select(UserRoleModel).where(
            UserRoleModel.user_id == user_id,
            UserRoleModel.role_id == role_id,
        )
        existing = self._session.execute(stmt).scalar_one_or_none()
        if existing is None:
            self._session.add(
                UserRoleModel(user_id=user_id, role_id=role_id)
            )
            self._session.flush()

    def revoke_role(self, user_id: int, role_id: int) -> None:
        """Revoke a role from a user (no-op if not assigned)."""
        stmt = select(UserRoleModel).where(
            UserRoleModel.user_id == user_id,
            UserRoleModel.role_id == role_id,
        )
        mapping = self._session.execute(stmt).scalar_one_or_none()
        if mapping is not None:
            self._session.delete(mapping)
            self._session.flush()

    def _permissions_for_role(self, role_id: int) -> tuple[Permission, ...]:
        stmt = select(PermissionModel).where(PermissionModel.role_id == role_id)
        models = self._session.execute(stmt).scalars().all()
        return tuple(
            Permission(
                id=p.id,
                role_id=p.role_id,
                resource=p.resource,
                action=p.action,
                max_classification=Classification(p.max_classification),
            )
            for p in models
        )

    def _to_domain(self, model: RoleModel) -> Role:
        return Role(
            id=model.id,
            name=model.name,
            description=model.description,
            permissions=self._permissions_for_role(model.id),
        )
