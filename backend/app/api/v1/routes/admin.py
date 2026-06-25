"""Admin API routes: user management, role assignment, dead-letter ops, and metrics.

All endpoints require the caller to be an authenticated user whose account
carries the ``admin`` role. The RBAC guard is applied via the
``_require_admin`` dependency and is enforced before any data access.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.api.v1.schemas import (
    AdminMetricsResponse,
    AssignRoleRequest,
    CreateUserRequest,
    FailedEventListResponse,
    FailedEventResponse,
    RoleResponse,
    SetUserActiveRequest,
    UserListResponse,
    UserResponse,
)
from app.core.metrics import MetricsCollector
from app.dependencies import (
    get_current_principal,
    get_failed_event_repository,
    get_metrics_collector,
    get_role_repository,
    get_user_repository,
)
from app.repositories.failed_event_repository import FailedEventRepository
from app.repositories.role_repository import RoleRepository
from app.repositories.user_repository import UserRepository

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


def _require_admin(
    principal=Depends(get_current_principal),
    user_repo: UserRepository = Depends(get_user_repository),
    role_repo: RoleRepository = Depends(get_role_repository),
) -> None:
    """Raise 403 if the caller does not hold the 'admin' role."""
    if principal is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    user = user_repo.get_by_username(principal.username)
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    roles = role_repo.get_roles_for_user(user.id)
    if not any(r.name == "admin" for r in roles):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")


# --------------------------------------------------------------------------- #
#  User management                                                              #
# --------------------------------------------------------------------------- #


@router.get(
    "/users",
    response_model=UserListResponse,
    dependencies=[Depends(_require_admin)],
)
def list_users(
    user_repo: UserRepository = Depends(get_user_repository),
) -> UserListResponse:
    users = user_repo.list_all()
    items = [
        UserResponse(
            id=u.id,
            username=u.username,
            email=u.email,
            is_active=u.is_active,
            created_at=u.created_at,
            roles=list(u.role_names),
        )
        for u in users
    ]
    return UserListResponse(items=items, total=len(items))


@router.post(
    "/users",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_require_admin)],
)
def create_user(
    body: CreateUserRequest,
    user_repo: UserRepository = Depends(get_user_repository),
) -> UserResponse:
    user = user_repo.create(
        username=body.username,
        email=body.email,
        windows_sid=body.windows_sid,
    )
    return UserResponse(
        id=user.id,
        username=user.username,
        email=user.email,
        is_active=user.is_active,
        created_at=user.created_at,
        roles=list(user.role_names),
    )


@router.patch(
    "/users/{user_id}/active",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    dependencies=[Depends(_require_admin)],
)
def set_user_active(
    user_id: int,
    body: SetUserActiveRequest,
    user_repo: UserRepository = Depends(get_user_repository),
) -> Response:
    user = user_repo.get_by_id(user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    user_repo.set_active(user_id, body.is_active)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------------------------------- #
#  Role assignment                                                              #
# --------------------------------------------------------------------------- #


@router.get(
    "/roles",
    response_model=list[RoleResponse],
    dependencies=[Depends(_require_admin)],
)
def list_roles(
    role_repo: RoleRepository = Depends(get_role_repository),
) -> list[RoleResponse]:
    roles = role_repo.list_all()
    return [RoleResponse(id=r.id, name=r.name, description=r.description) for r in roles]


@router.post(
    "/users/{user_id}/roles",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    dependencies=[Depends(_require_admin)],
)
def assign_role(
    user_id: int,
    body: AssignRoleRequest,
    user_repo: UserRepository = Depends(get_user_repository),
    role_repo: RoleRepository = Depends(get_role_repository),
) -> Response:
    if user_repo.get_by_id(user_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if role_repo.get_by_id(body.role_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Role not found")
    role_repo.assign_role(user_id, body.role_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/users/{user_id}/roles/{role_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    dependencies=[Depends(_require_admin)],
)
def revoke_role(
    user_id: int,
    role_id: int,
    user_repo: UserRepository = Depends(get_user_repository),
    role_repo: RoleRepository = Depends(get_role_repository),
) -> Response:
    if user_repo.get_by_id(user_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    role_repo.revoke_role(user_id, role_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------------------------------- #
#  Dead-letter management                                                       #
# --------------------------------------------------------------------------- #


@router.get(
    "/dead-letter",
    response_model=FailedEventListResponse,
    dependencies=[Depends(_require_admin)],
)
def list_dead_letter(
    failed_event_repo: FailedEventRepository = Depends(get_failed_event_repository),
) -> FailedEventListResponse:
    events = failed_event_repo.list_unresolved()
    items = [
        FailedEventResponse(
            id=e.id,
            event_type=e.event_type,
            payload=e.payload,
            error_message=e.error_message,
            retry_count=e.retry_count,
            max_retries=e.max_retries,
            first_failed_at=e.first_failed_at,
            last_failed_at=e.last_failed_at,
            resolved=e.resolved,
            resolved_at=e.resolved_at,
        )
        for e in events
    ]
    return FailedEventListResponse(items=items, total=len(items))


@router.post(
    "/dead-letter/{event_id}/resolve",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    dependencies=[Depends(_require_admin)],
)
def resolve_dead_letter(
    event_id: int,
    failed_event_repo: FailedEventRepository = Depends(get_failed_event_repository),
) -> Response:
    event = failed_event_repo.get_by_id(event_id)
    if event is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")
    failed_event_repo.mark_resolved(event_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------------------------------- #
#  Metrics                                                                      #
# --------------------------------------------------------------------------- #


@router.get(
    "/metrics",
    response_model=AdminMetricsResponse,
    dependencies=[Depends(_require_admin)],
)
def get_metrics(
    metrics: MetricsCollector = Depends(get_metrics_collector),
) -> AdminMetricsResponse:
    snap = metrics.get_snapshot()
    return AdminMetricsResponse(**snap)
