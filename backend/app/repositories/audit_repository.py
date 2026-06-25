"""Audit repository: append-only audit event persistence."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.data.sql.models import AuditLogModel
from app.domain import AuditAction
from app.domain.audit_log import AuditEvent


class AuditRepository:
    """Write and read access to immutable audit events."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def log_event(
        self,
        *,
        action: AuditAction,
        resource_type: str,
        user_id: int | None = None,
        resource_id: str | None = None,
        details: str | None = None,
        ip_address: str | None = None,
    ) -> None:
        """Append a new audit event."""
        self._session.add(
            AuditLogModel(
                user_id=user_id,
                action=action.value,
                resource_type=resource_type,
                resource_id=resource_id,
                details=details,
                ip_address=ip_address,
            )
        )
        self._session.flush()

    def get_events_by_user(self, user_id: int, limit: int = 100) -> list[AuditEvent]:
        """Return recent audit events for a user."""
        stmt = (
            select(AuditLogModel)
            .where(AuditLogModel.user_id == user_id)
            .order_by(AuditLogModel.timestamp.desc())
            .limit(limit)
        )
        models = self._session.execute(stmt).scalars().all()
        return [self._to_domain(m) for m in models]

    def list_recent(
        self, limit: int = 100, action: AuditAction | None = None
    ) -> list[AuditEvent]:
        """Return the most recent audit events, optionally filtered by action."""
        stmt = select(AuditLogModel).order_by(AuditLogModel.timestamp.desc())
        if action is not None:
            stmt = stmt.where(AuditLogModel.action == action.value)
        stmt = stmt.limit(limit)
        models = self._session.execute(stmt).scalars().all()
        return [self._to_domain(m) for m in models]

    def _to_domain(self, model: AuditLogModel) -> AuditEvent:
        return AuditEvent(
            id=model.id,
            user_id=model.user_id,
            action=AuditAction(model.action),
            resource_type=model.resource_type,
            resource_id=model.resource_id,
            timestamp=model.timestamp,
            details=model.details,
            ip_address=model.ip_address,
        )
