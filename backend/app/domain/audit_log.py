"""Audit log domain entity."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.domain import AuditAction


@dataclass(frozen=True)
class AuditEvent:
    """An immutable audit record for a governed action."""

    id: int
    user_id: int | None
    action: AuditAction
    resource_type: str
    resource_id: str | None
    timestamp: datetime
    details: str | None
    ip_address: str | None
