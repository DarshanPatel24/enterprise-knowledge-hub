"""RBAC service: permission resolution and pre-retrieval filtering.

This service is the single authority for access decisions. It resolves a
user's effective permissions and produces a `RetrievalFilter` that MUST be
applied before any retrieval candidate selection (vector or lexical).
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.exceptions import SecurityError
from app.domain import Classification
from app.domain.role import Role
from app.repositories.role_repository import RoleRepository
from app.repositories.user_repository import UserRepository

# Ordering of classifications from least to most sensitive.
_CLASSIFICATION_ORDER: list[Classification] = [
    Classification.PUBLIC,
    Classification.INTERNAL,
    Classification.CONFIDENTIAL,
    Classification.RESTRICTED,
]


@dataclass(frozen=True)
class RetrievalFilter:
    """Security constraints applied before retrieval candidate selection."""

    role_ids: tuple[int, ...]
    role_names: tuple[str, ...]
    allowed_classifications: tuple[str, ...]


class RBACService:
    """Resolves permissions and builds security filters for retrieval."""

    def __init__(
        self,
        user_repository: UserRepository,
        role_repository: RoleRepository,
    ) -> None:
        self._users = user_repository
        self._roles = role_repository

    def _max_classification(self, roles: list[Role]) -> Classification | None:
        """Return the highest classification ceiling across the user's roles."""
        ceiling: Classification | None = None
        for role in roles:
            for perm in role.permissions:
                idx = _CLASSIFICATION_ORDER.index(perm.max_classification)
                if ceiling is None or idx > _CLASSIFICATION_ORDER.index(ceiling):
                    ceiling = perm.max_classification
        return ceiling

    def allowed_classifications(self, roles: list[Role]) -> list[Classification]:
        """Return all classifications at or below the user's ceiling."""
        ceiling = self._max_classification(roles)
        if ceiling is None:
            return []
        ceiling_idx = _CLASSIFICATION_ORDER.index(ceiling)
        return _CLASSIFICATION_ORDER[: ceiling_idx + 1]

    def can_access_classification(
        self, roles: list[Role], classification: Classification
    ) -> bool:
        """Return True if the user's roles permit the given classification."""
        return classification in self.allowed_classifications(roles)

    def build_retrieval_filter(self, user_id: int) -> RetrievalFilter:
        """Build the security filter for a user, enforcing active status.

        Raises SecurityError when the user does not exist, is inactive, or has
        no effective access. This filter is consumed by retrieval to constrain
        candidates before ranking.
        """
        user = self._users.get_by_id(user_id)
        if user is None:
            raise SecurityError("User not found", details=f"user_id={user_id}")
        if not user.is_active:
            raise SecurityError("User is inactive", details=f"user_id={user_id}")

        roles = self._roles.get_roles_for_user(user_id)
        if not roles:
            raise SecurityError("User has no roles", details=f"user_id={user_id}")

        allowed = self.allowed_classifications(roles)
        if not allowed:
            raise SecurityError("User has no accessible classifications")

        return RetrievalFilter(
            role_ids=tuple(r.id for r in roles),
            role_names=tuple(r.name for r in roles),
            allowed_classifications=tuple(c.value for c in allowed),
        )
