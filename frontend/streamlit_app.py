"""Enterprise Knowledge Hub — Streamlit chat window.

A single, ChatGPT-style chat window for the anonymous, local-first technical
support assistant. The user types a question and may attach or paste a
screenshot; every turn is sent to the backend chat API, which performs grounded
retrieval and generates the answer. This module is presentation-only: it holds
no business logic. The API base URL is read from the ``API_BASE_URL``
environment variable (default ``http://localhost:8000``); there is no login and
no in-app configuration. Citations, the confidence score, and the mandated
fallback are always surfaced.
"""

from __future__ import annotations

import base64
import io
import os
import time

import streamlit as st

from utils.api_client import EnterpriseKnowledgeClient
from utils.chat_runner import ChatJob

_DEFAULT_API_BASE_URL = "http://localhost:8000"
_MAX_IMAGE_WIDTH = 1280
_MAX_HISTORY_TURNS = 6
_IMAGE_TYPES = ["png", "jpg", "jpeg", "bmp", "webp"]


def _build_client() -> EnterpriseKnowledgeClient:
    base_url = os.environ.get("API_BASE_URL", _DEFAULT_API_BASE_URL)
    return EnterpriseKnowledgeClient(base_url=base_url)


def _init_session_state() -> None:
    if "client" not in st.session_state:
        st.session_state.client = _build_client()
    if "chat_history" not in st.session_state:
        st.session_state.chat_history = []
    if "staged_image" not in st.session_state:
        st.session_state.staged_image = None
    if "chat_job" not in st.session_state:
        st.session_state.chat_job = None


def _encode_screenshot(raw: bytes) -> str | None:
    """Downscale (if needed) and base64-encode a screenshot as PNG."""
    try:
        from PIL import Image
    except ImportError:
        # Pillow unavailable: send the original bytes unchanged.
        return base64.b64encode(raw).decode("ascii")

    try:
        image = Image.open(io.BytesIO(raw))
        image.load()
    except Exception:  # noqa: BLE001 - any decode failure means skip the image
        st.error("Could not read the attached image. Please try a different file.")
        return None

    if image.mode not in ("RGB", "L"):
        image = image.convert("RGB")
    if image.width > _MAX_IMAGE_WIDTH:
        ratio = _MAX_IMAGE_WIDTH / float(image.width)
        new_size = (_MAX_IMAGE_WIDTH, int(image.height * ratio))
        image = image.resize(new_size)

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def _render_citations(citations: list[dict]) -> None:
    if not citations:
        return
    with st.expander(f"Citations ({len(citations)})"):
        rows = [
            {
                "Title": c.get("title"),
                "Source": c.get("source_locator"),
                "Page": c.get("page_number"),
                "Section": c.get("section_name"),
                "Heading path": c.get("heading_path"),
                "Score": round(c.get("score", 0.0), 4),
            }
            for c in citations
        ]
        st.dataframe(rows, use_container_width=True, hide_index=True)


def _render_transcript() -> None:
    for turn in st.session_state.chat_history:
        with st.chat_message(turn["role"]):
            if turn.get("stopped"):
                # Stopped turns get a distinct info style, not a chat bubble body.
                st.info("\u23f9 Generation stopped.")
            elif turn.get("fallback_used"):
                st.warning(turn["content"])
            else:
                st.markdown(turn["content"])
                image_bytes = turn.get("image_bytes")
                if image_bytes is not None:
                    st.image(image_bytes, width=300)
                confidence = turn.get("confidence")
                if turn["role"] == "assistant" and confidence is not None:
                    st.caption(f"Confidence: {confidence:.2f}")
            if turn["role"] == "assistant" and not turn.get("stopped"):
                _render_citations(turn.get("citations", []))


def _render_paste_control() -> None:
    """Render a clipboard-paste button and a preview of any staged image."""
    try:
        from streamlit_paste_button import paste_image_button
    except ImportError:
        paste_image_button = None

    if paste_image_button is not None:
        pasted = paste_image_button(
            "📋 Paste screenshot",
            errors="ignore",
        )
        image_data = getattr(pasted, "image_data", None)
        if image_data is not None:
            buffer = io.BytesIO()
            image_data.convert("RGB").save(buffer, format="PNG")
            st.session_state.staged_image = buffer.getvalue()

    if st.session_state.staged_image is not None:
        preview_col, remove_col = st.columns([4, 1])
        with preview_col:
            st.image(
                st.session_state.staged_image,
                caption="Screenshot ready to send",
                width=200,
            )
        with remove_col:
            if st.button("Remove", use_container_width=True):
                st.session_state.staged_image = None
                st.rerun()


def _start_turn(text: str, image_bytes: bytes | None) -> None:
    """Append the user turn and start a cancellable background request."""
    image_b64 = _encode_screenshot(image_bytes) if image_bytes else None

    st.session_state.chat_history.append(
        {"role": "user", "content": text, "image_bytes": image_bytes}
    )

    history = [
        {"role": t["role"], "content": t["content"]}
        for t in st.session_state.chat_history[:-1]
        if not t.get("stopped")
    ][-_MAX_HISTORY_TURNS:]

    job = ChatJob(
        st.session_state.client,
        text=text,
        history=history,
        image_b64=image_b64,
    )
    job.start()
    st.session_state.chat_job = job
    st.rerun()


def _finalize_job(job: ChatJob) -> None:
    """Append the assistant turn from a completed streaming job."""
    if job.error is not None:
        st.session_state.chat_history.append(
            {"role": "assistant", "content": job.error, "fallback_used": True}
        )
        return
    st.session_state.chat_history.append(
        {
            "role": "assistant",
            "content": job.get_partial() or "",
            "confidence": job.confidence,
            "fallback_used": job.fallback_used,
            "citations": job.citations,
        }
    )


def _render_pending_job() -> None:
    """Render the in-flight assistant bubble with live token streaming."""
    job: ChatJob = st.session_state.chat_job
    partial = job.get_partial()

    with st.chat_message("assistant"):
        if partial:
            # Live streaming: show accumulated tokens with a blinking cursor.
            st.markdown(partial + " ▌")
            # Citations arrive before any token (meta event), so we can show
            # them immediately once populated.
            if job.citations:
                _render_citations(job.citations)
        else:
            st.caption("Thinking…")
        stop = st.button(
            "⏹ Stop",
            key="stop_streaming",
            use_container_width=False,
            help="Stop generating and return to the chat.",
        )

    if stop:
        job.cancel()
        st.session_state.chat_job = None
        st.session_state.chat_history.append(
            {
                "role": "assistant",
                "content": partial or "_Stopped._",
                "fallback_used": False,
                "stopped": True,
            }
        )
        st.rerun()

    if job.done:
        st.session_state.chat_job = None
        _finalize_job(job)
        st.rerun()

    # Poll more frequently while tokens are flowing to reduce perceived latency.
    time.sleep(0.05 if partial else 0.2)
    st.rerun()


def main() -> None:
    st.set_page_config(
        page_title="Knowledge Hub Chat",
        page_icon="💬",
        layout="centered",
        initial_sidebar_state="collapsed",
    )
    _init_session_state()

    header_col, action_col = st.columns([4, 1])
    with header_col:
        st.subheader("Knowledge Hub Chat")
    with action_col:
        if st.button(
            "Reset",
            use_container_width=True,
            help="Clear this conversation and any attached screenshot and start over.",
        ):
            if st.session_state.chat_job is not None:
                st.session_state.chat_job.cancel()
                st.session_state.chat_job = None
            st.session_state.chat_history = []
            st.session_state.staged_image = None
            st.rerun()

    if not st.session_state.chat_history:
        st.caption("Ready when you are. Ask a question or attach a screenshot.")

    _render_transcript()

    # While a request is in flight, show the Stop button instead of the input
    # and keep polling so the click is handled promptly.
    if st.session_state.chat_job is not None:
        _render_pending_job()
        return

    _render_paste_control()

    submission = st.chat_input(
        "Ask anything…",
        accept_file=True,
        file_type=_IMAGE_TYPES,
    )
    if not submission:
        return

    text = (submission.text or "").strip()
    files = submission.files or []
    image_bytes: bytes | None = None
    if files:
        image_bytes = files[0].getvalue()
    elif st.session_state.staged_image is not None:
        image_bytes = st.session_state.staged_image

    if not text and image_bytes is None:
        return

    if not text:
        text = "Please describe what is shown in this screenshot."

    st.session_state.staged_image = None
    _start_turn(text, image_bytes)


if __name__ == "__main__":
    main()
