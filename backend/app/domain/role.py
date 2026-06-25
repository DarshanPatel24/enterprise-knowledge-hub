"""Role and permission domain entities."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.domain import Classification


@dataclass(frozen=True)
class Permission:
    """A single permission grant attached to a role.

    `resource` is a logical resource selector (for example ``document:*``).
    `action` is the allowed operation (for example ``READ``).
    `max_classification` is the highest classification this permission may access.
    """

    id: int
    role_id: int
    resource: str
    action: str
    max_classification: Classification


@dataclass(frozen=True)
class Role:
    """A named role grouping a set of permissions."""

    id: int
    name: str
    description: str | None
    permissions: tuple[Permission, ...] = field(default_factory=tuple)
