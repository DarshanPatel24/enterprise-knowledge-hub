"""Audit log inspection endpoints (read-only).

Thin HTTP layer exposing recent audit events for compliance and operational
review. No business logic lives here.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.api.v1.schemas import AuditEventResponse, AuditListResponse
from app.core.exceptions import SecurityError, ValidationError
from app.core.security import Principal
from app.dependencies import get_audit_repository, get_current_principal
from app.domain import AuditAction
from app.domain.audit_log import AuditEvent
from app.repositories.audit_repository import AuditRepository

router = APIRouter(prefix="/api/v1/audit", tags=["audit"])


def _require_principal(principal: Principal | None) -> Principal:
    if principal is None:
        raise SecurityError("Authentication required")
    return principal


def _to_response(event: AuditEvent) -> AuditEventResponse:
    return AuditEventResponse(
        id=event.id,
        action=event.action.value,
        resource_type=event.resource_type,
        resource_id=event.resource_id,
        user_id=event.user_id,
        details=event.details,
        timestamp=event.timestamp,
    )


@router.get("", response_model=AuditListResponse)
def list_audit(
    limit: int = Query(default=100, ge=1, le=500),
    action: str | None = Query(default=None),
    principal: Principal | None = Depends(get_current_principal),
    audit_repo: AuditRepository = Depends(get_audit_repository),
) -> AuditListResponse:
    """List the most recent audit events, optionally filtered by action."""
    _require_principal(principal)
    action_filter: AuditAction | None = None
    if action is not None:
        try:
            action_filter = AuditAction(action)
        except ValueError as exc:
            raise ValidationError(
                "Unknown audit action", details=action
            ) from exc
    events = audit_repo.list_recent(limit=limit, action=action_filter)
    items = [_to_response(e) for e in events]
    return AuditListResponse(items=items, total=len(items))
