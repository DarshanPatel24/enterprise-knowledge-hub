"""Chat endpoint: grounded, multimodal question answering.

Thin HTTP layer: validates input, delegates retrieval and multimodal
generation to the chat generator, and maps the result to the response schema.
This deployment is anonymous chat-only, so no caller identity is resolved and
retrieval runs without RBAC/classification filtering. No business logic lives
here.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.v1.schemas import ChatRequest, ChatResponse, CitationResponse
from app.core.logger import get_logger
from app.dependencies import get_chat_generator
from app.services.generation.answer_generator import AnswerResult
from app.services.generation.chat_generator import ChatGenerator

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/chat", tags=["chat"])

# Only the most recent turns are sent to the model to bound prompt size.
_MAX_HISTORY_TURNS = 6


def _to_response(result: AnswerResult) -> ChatResponse:
    return ChatResponse(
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


@router.post("", response_model=ChatResponse)
def chat(
    request: ChatRequest,
    chat_generator: ChatGenerator = Depends(get_chat_generator),
) -> ChatResponse:
    """Answer a chat message using grounded retrieval (anonymous access)."""
    history = [(m.role, m.content) for m in request.history[-_MAX_HISTORY_TURNS:]]
    result = chat_generator.answer(
        request.message,
        user_id=None,
        history=history,
        image_b64=request.image_b64,
        top_k=request.top_k,
    )
    return _to_response(result)
