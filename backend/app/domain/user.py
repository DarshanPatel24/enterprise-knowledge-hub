"""User domain entity."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class User:
    """A platform user resolved from Windows-integrated identity.

    This is a pure domain entity, decoupled from ORM and API schemas.
    """

    id: int
    username: str
    email: str | None
    windows_sid: str | None
    is_active: bool
    created_at: datetime
    role_names: tuple[str, ...] = field(default_factory=tuple)
