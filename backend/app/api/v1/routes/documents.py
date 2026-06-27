"""Document management endpoints (list, upload/ingest, delete).

Thin HTTP layer: validates input, resolves the caller, delegates ingestion to
the orchestrator service, and maps domain entities to response schemas. No
business logic lives here.
"""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile

from app.api.v1.schemas import (
    DocumentListResponse,
    DocumentResponse,
    UploadResponse,
)
from app.config import Settings
from app.core.exceptions import NotFoundError, SecurityError, ValidationError
from app.core.logger import get_logger
from app.core.security import Principal
from app.dependencies import (
    get_app_settings,
    get_current_principal,
    get_document_repository,
    get_ingestion_orchestrator,
    get_role_repository,
    get_user_repository,
)
from app.domain import Classification, DocumentStatus, SourceType
from app.domain.document import Document
from app.repositories.document_repository import DocumentRepository
from app.repositories.role_repository import RoleRepository
from app.repositories.user_repository import UserRepository
from app.services.ingestion.ingestion_orchestrator import IngestionOrchestrator
from app.services.security.rbac_service import RBACService

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])

_LISTED_STATUSES = (
    DocumentStatus.INDEXED,
    DocumentStatus.PROCESSING,
    DocumentStatus.FAILED,
)


def _require_principal(principal: Principal | None) -> Principal:
    if principal is None:
        raise SecurityError("Authentication required")
    return principal


def _resolve_user_id(principal: Principal, user_repo: UserRepository) -> int | None:
    user = user_repo.get_by_username(principal.username)
    return user.id if user else None


def _acl_for_classification(
    classification: Classification, role_repo: RoleRepository
) -> tuple[tuple[str, ...], tuple[int, ...]]:
    """Return role names and ids permitted to access a classification."""
    rbac = RBACService(user_repository=None, role_repository=role_repo)  # type: ignore[arg-type]
    names: list[str] = []
    ids: list[int] = []
    for role in role_repo.list_all():
        if rbac.can_access_classification([role], classification):
            names.append(role.name)
            ids.append(role.id)
    return tuple(names), tuple(ids)


def _to_response(document: Document) -> DocumentResponse:
    return DocumentResponse(
        id=document.id,
        title=document.title,
        source_type=document.source_type.value,
        source_locator=document.source_locator,
        classification=document.classification.value,
        status=document.status.value,
        indexed_at=document.indexed_at,
    )


@router.get("", response_model=DocumentListResponse)
def list_documents(
    principal: Principal | None = Depends(get_current_principal),
    document_repo: DocumentRepository = Depends(get_document_repository),
) -> DocumentListResponse:
    """List known documents (indexed, processing, or failed)."""
    _require_principal(principal)
    items: list[DocumentResponse] = []
    for status in _LISTED_STATUSES:
        items.extend(_to_response(doc) for doc in document_repo.list_by_status(status))
    return DocumentListResponse(items=items, total=len(items))


@router.post("/upload", response_model=UploadResponse, status_code=201)
def upload_document(
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    classification: str | None = Form(default=None),
    principal: Principal | None = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    user_repo: UserRepository = Depends(get_user_repository),
    role_repo: RoleRepository = Depends(get_role_repository),
    orchestrator: IngestionOrchestrator = Depends(get_ingestion_orchestrator),
) -> UploadResponse:
    """Upload and ingest a single document."""
    caller = _require_principal(principal)
    classification_value = classification or settings.default_document_classification
    try:
        resolved_classification = Classification(classification_value)
    except ValueError as exc:
        raise ValidationError(
            "Invalid classification", details=classification_value
        ) from exc

    if not file.filename:
        raise ValidationError("Uploaded file has no name")

    temp_dir = Path(settings.ingestion_temp_dir)
    temp_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(file.filename).name
    resolved_title = title or Path(safe_name).stem
    temp_path = temp_dir / f"{uuid.uuid4().hex}_{safe_name}"
    try:
        with temp_path.open("wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        acl_names, acl_ids = _acl_for_classification(resolved_classification, role_repo)
        document_id = orchestrator.ingest_file(
            temp_path,
            title=resolved_title,
            classification=resolved_classification,
            acl_role_names=acl_names,
            acl_role_ids=acl_ids,
            source_type=SourceType.UPLOAD,
            user_id=_resolve_user_id(caller, user_repo),
            mime_type=file.content_type,
        )
    finally:
        temp_path.unlink(missing_ok=True)
    return UploadResponse(
        document_id=document_id,
        title=resolved_title,
        status=DocumentStatus.INDEXED.value,
    )


@router.delete("/{document_id}", status_code=204, response_class=Response)
def delete_document(
    document_id: int,
    principal: Principal | None = Depends(get_current_principal),
    user_repo: UserRepository = Depends(get_user_repository),
    document_repo: DocumentRepository = Depends(get_document_repository),
    orchestrator: IngestionOrchestrator = Depends(get_ingestion_orchestrator),
) -> Response:
    """Soft-delete a document and remove its vectors and chunks."""
    caller = _require_principal(principal)
    document = document_repo.get_by_id(document_id)
    if document is None:
        raise NotFoundError("Document not found", details=f"document_id={document_id}")
    orchestrator.delete_file(
        document.source_locator,
        user_id=_resolve_user_id(caller, user_repo),
    )
    return Response(status_code=204)
