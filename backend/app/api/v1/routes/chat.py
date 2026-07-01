"""Chat endpoint: grounded, multimodal question answering.

Thin HTTP layer: validates input, delegates retrieval and multimodal
generation to the chat generator, and maps the result to the response schema.
This deployment is anonymous chat-only, so no caller identity is resolved and
retrieval runs without RBAC/classification filtering. No business logic lives
here.
"""

from __future__ import annotations

import json as _json

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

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


@router.post("/stream")
def chat_stream(
    request: ChatRequest,
    chat_generator: ChatGenerator = Depends(get_chat_generator),
) -> StreamingResponse:
    """Stream a grounded chat answer token-by-token using Server-Sent Events.

    The response is a ``text/event-stream`` with three event types:

    * ``meta`` — emitted first, immediately after retrieval completes.
      Contains citations, confidence, and fallback_used.  The frontend can
      render the citation panel before the first token arrives.
    * ``token`` — one event per LLM output fragment (text field).
    * ``error`` — emitted if generation fails mid-stream; ``message`` field
      contains a human-readable description.
    * ``done`` — final event; signals the stream is complete.
    """
    history = [(m.role, m.content) for m in request.history[-_MAX_HISTORY_TURNS:]]
    meta, token_iter = chat_generator.answer_stream(
        request.message,
        user_id=None,
        history=history,
        image_b64=request.image_b64,
        top_k=request.top_k,
    )

    def _generate():
        # --- meta event (citations + confidence available before first token) ---
        meta_payload = {
            "type": "meta",
            "citations": [
                {
                    "title": c.title,
                    "source_locator": c.source_locator,
                    "page_number": c.page_number,
                    "section_name": c.section_name,
                    "heading_path": c.heading_path,
                    "score": c.score,
                }
                for c in meta.citations
            ],
            "confidence": meta.confidence,
            "fallback_used": meta.fallback_used,
        }
        yield f"data: {_json.dumps(meta_payload)}\n\n"

        # --- token events ---
        try:
            for token in token_iter:
                yield f"data: {_json.dumps({'type': 'token', 'text': token})}\n\n"
        except Exception as exc:  # noqa: BLE001 - surface as error event
            logger.warning("chat_stream_generation_error", error=str(exc))
            yield f"data: {_json.dumps({'type': 'error', 'message': str(exc)})}\n\n"
            return

        # --- done event ---
        yield f"data: {_json.dumps({'type': 'done'})}\n\n"

    return StreamingResponse(
        _generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
