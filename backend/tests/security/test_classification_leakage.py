"""Classification leakage prevention tests.

Verifies that a user's classification ceiling is enforced both at the RBAC
policy layer and at the retrieval pre-filter, so candidates above the ceiling
are never selectable.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from app.domain import Classification
from app.domain.role import Role
from app.domain.user import User
from app.services.retrieval.hybrid_search import HybridSearchService
from app.services.security.rbac_service import RBACService
from tests.conftest import FakeRoleRepository, FakeUserRepository


def _empty_rbac() -> RBACService:
    return RBACService(
        user_repository=FakeUserRepository({}),  # type: ignore[arg-type]
        role_repository=FakeRoleRepository({}),  # type: ignore[arg-type]
    )


def test_viewer_ceiling_excludes_sensitive(viewer_role: Role) -> None:
    allowed = _empty_rbac().allowed_classifications([viewer_role])
    assert Classification.CONFIDENTIAL not in allowed
    assert Classification.RESTRICTED not in allowed
    assert allowed == [Classification.PUBLIC, Classification.INTERNAL]


def test_admin_ceiling_allows_all(admin_role: Role) -> None:
    allowed = _empty_rbac().allowed_classifications([admin_role])
    assert set(allowed) == {
        Classification.PUBLIC,
        Classification.INTERNAL,
        Classification.CONFIDENTIAL,
        Classification.RESTRICTED,
    }


def test_search_prefilters_with_viewer_classifications(
    active_user: User, viewer_role: Role
) -> None:
    rbac = RBACService(
        user_repository=FakeUserRepository({active_user.id: active_user}),  # type: ignore[arg-type]
        role_repository=FakeRoleRepository({active_user.id: [viewer_role]}),  # type: ignore[arg-type]
    )

    embedder = MagicMock()
    embedder.embed_one.return_value = [0.1] * 4
    vector_store = MagicMock()
    vector_store.search.return_value = []
    chunk_repo = MagicMock()
    chunk_repo.bm25_search.return_value = []
    document_repo = MagicMock()

    service = HybridSearchService(
        embedder=embedder,
        vector_store=vector_store,
        chunk_repository=chunk_repo,
        document_repository=document_repo,
        rbac_service=rbac,
    )

    service.search("query", user_id=active_user.id, top_k=5)

    _, kwargs = vector_store.search.call_args
    allowed = kwargs["allowed_classifications"]
    assert "Confidential" not in allowed
    assert "Restricted" not in allowed
    assert set(allowed) == {"Public", "Internal"}

    _, bm_kwargs = chunk_repo.bm25_search.call_args
    assert "Confidential" not in bm_kwargs["allowed_classifications"]
