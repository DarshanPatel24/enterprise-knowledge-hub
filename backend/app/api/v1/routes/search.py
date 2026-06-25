"""Search endpoint: grounded, security-filtered question answering.

Thin HTTP layer: validates input, resolves the caller, delegates retrieval and
generation to the answer generator, and maps the result to the response
schema. No business logic lives here.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.v1.schemas import CitationResponse, SearchRequest, SearchResponse
from app.core.exceptions import SecurityError
from app.core.logger import get_logger
from app.core.security import Principal
from app.dependencies import (
    get_answer_generator,
    get_current_principal,
    get_user_repository,
)
from app.repositories.user_repository import UserRepository
from app.services.generation.answer_generator import AnswerGenerator, AnswerResult

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/search", tags=["search"])


def _require_principal(principal: Principal | None) -> Principal:
    if principal is None:
        raise SecurityError("Authentication required")
    return principal


def _to_response(query: str, result: AnswerResult) -> SearchResponse:
    return SearchResponse(
        query=query,
        answer=result.answer,
        citations=[
            CitationResponse(
                title=c.title,
                source_locator=c.source_locator,
                page_number=c.page_number,
                section_name=c.section_name,
                heading_path=c.heading_path,
                score=c.score,
            )
            for c in result.citations
        ],
        confidence=result.confidence,
        fallback_used=result.fallback_used,
    )


@router.post("", response_model=SearchResponse)
def search(
    request: SearchRequest,
    principal: Principal | None = Depends(get_current_principal),
    user_repo: UserRepository = Depends(get_user_repository),
    answer_generator: AnswerGenerator = Depends(get_answer_generator),
) -> SearchResponse:
    """Answer a question using grounded, security-filtered retrieval."""
    caller = _require_principal(principal)
    user = user_repo.get_by_username(caller.username)
    if user is None:
        raise SecurityError("Unknown user", details=caller.username)
    result = answer_generator.answer(
        request.query, user_id=user.id, top_k=request.top_k
    )
    return _to_response(request.query, result)
