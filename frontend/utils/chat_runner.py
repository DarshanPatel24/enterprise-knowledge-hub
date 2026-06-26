"""Background chat runner for a responsive, cancellable UI.

Streamlit runs the page script on a single thread, so a blocking backend call
would freeze the UI (including a Stop button). This helper runs the chat request
on a daemon thread and exposes ``cancel()``, which closes the underlying HTTP
client to abort an in-flight request. The worker writes only to its own
attributes (never to Streamlit session state), so it is safe to poll from the
page thread.
"""

from __future__ import annotations

import threading
from typing import Any

import httpx

from utils.api_client import EnterpriseKnowledgeClient

# Generous cap; the user can stop manually, so we do not want premature timeouts.
_JOB_TIMEOUT_SECONDS = 600.0


class ChatJob:
    """Runs a single chat request on a background thread with cancellation."""

    def __init__(
        self,
        client: EnterpriseKnowledgeClient,
        *,
        text: str,
        history: list[dict[str, str]],
        image_b64: str | None,
    ) -> None:
        self.text = text
        self.result: dict[str, Any] | None = None
        self.error: str | None = None
        self.done: bool = False
        self.cancelled: bool = False

        self._client = client
        self._history = history
        self._image_b64 = image_b64
        self._http = httpx.Client(timeout=_JOB_TIMEOUT_SECONDS)
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        """Begin processing on the background thread."""
        self._thread.start()

    def _run(self) -> None:
        try:
            self.result = self._client.chat(
                self.text,
                history=self._history,
                image_b64=self._image_b64,
                http_client=self._http,
            )
        except Exception as exc:  # noqa: BLE001 - surfaced to the UI as text
            if not self.cancelled:
                self.error = str(exc)
        finally:
            self.done = True
            self._http.close()

    def cancel(self) -> None:
        """Abort the in-flight request by closing the HTTP client."""
        self.cancelled = True
        try:
            self._http.close()
        except Exception:  # noqa: BLE001 - best-effort abort
            pass
