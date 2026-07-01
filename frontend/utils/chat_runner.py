"""Background chat runner for a responsive, cancellable, streaming UI.

Streamlit runs the page script on a single thread, so a blocking backend call
would freeze the UI (including a Stop button). This helper runs the chat
request on a daemon thread and exposes ``cancel()``, which closes the
underlying HTTP client to abort an in-flight request.

The worker consumes the ``/api/v1/chat/stream`` SSE endpoint and accumulates
tokens into ``partial_answer`` protected by a threading.Lock, so the
Streamlit page thread can safely read the growing answer on every rerun.
Citations and confidence arrive in the first SSE ``meta`` event (before any
tokens) so they are displayable immediately.
"""

from __future__ import annotations

import threading
from typing import Any

import httpx

from utils.api_client import EnterpriseKnowledgeClient

# Generous cap; the user can stop manually, so we do not want premature timeouts.
_JOB_TIMEOUT_SECONDS = 600.0


class ChatJob:
    """Runs a single streaming chat request on a background thread."""

    def __init__(
        self,
        client: EnterpriseKnowledgeClient,
        *,
        text: str,
        history: list[dict[str, str]],
        image_b64: str | None,
    ) -> None:
        self.text = text
        self.error: str | None = None
        self.done: bool = False
        self.cancelled: bool = False

        # Streaming fields — written by the background thread, read by the
        # Streamlit page thread. All access to partial_answer uses _lock.
        self.citations: list[dict[str, Any]] = []
        self.confidence: float = 0.0
        self.fallback_used: bool = False
        self._partial_answer: str = ""
        self._lock = threading.Lock()

        self._client = client
        self._history = history
        self._image_b64 = image_b64
        self._http = httpx.Client(timeout=_JOB_TIMEOUT_SECONDS)
        self._thread = threading.Thread(target=self._run, daemon=True)

    # -- public interface ------------------------------------------------

    def start(self) -> None:
        """Begin processing on the background thread."""
        self._thread.start()

    def get_partial(self) -> str:
        """Thread-safe read of the accumulated answer text so far."""
        with self._lock:
            return self._partial_answer

    def cancel(self) -> None:
        """Abort the in-flight request by closing the HTTP client."""
        self.cancelled = True
        try:
            self._http.close()
        except Exception:  # noqa: BLE001 - best-effort abort
            pass

    # -- background worker -----------------------------------------------

    def _run(self) -> None:
        try:
            for event in self._client.chat_stream(
                self.text,
                history=self._history,
                image_b64=self._image_b64,
                http_client=self._http,
            ):
                if self.cancelled:
                    break
                event_type = event.get("type")
                if event_type == "meta":
                    self.citations = event.get("citations", [])
                    self.confidence = event.get("confidence", 0.0)
                    self.fallback_used = event.get("fallback_used", False)
                elif event_type == "token":
                    with self._lock:
                        self._partial_answer += event.get("text", "")
                elif event_type == "error":
                    self.error = event.get("message", "Unknown streaming error")
                    break
                elif event_type == "done":
                    break
        except Exception as exc:  # noqa: BLE001 - surfaced to the UI as text
            if not self.cancelled:
                self.error = str(exc)
        finally:
            self.done = True
            self._http.close()
