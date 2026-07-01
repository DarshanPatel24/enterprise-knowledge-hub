"""HTTP client for the Enterprise Knowledge Hub chat API.

A thin client for the anonymous chat endpoint used by the Streamlit UI. This
deployment is chat-only and anonymous, so no identity header is sent. The
client performs no business logic.
"""

from __future__ import annotations

import json as _json
from collections.abc import Iterator
from typing import Any

import httpx

_DEFAULT_TIMEOUT = 120.0


class EnterpriseKnowledgeClient:
    """Typed wrapper around the backend chat API for the Streamlit frontend."""

    def __init__(self, base_url: str) -> None:
        self._base_url = base_url.rstrip("/")

    # -- internal helpers ------------------------------------------------

    def _request(
        self,
        method: str,
        path: str,
        *,
        json: Any | None = None,
        params: dict[str, Any] | None = None,
        http_client: httpx.Client | None = None,
    ) -> Any:
        url = f"{self._base_url}{path}"
        try:
            if http_client is not None:
                # Caller-supplied client (used so a long request can be
                # cancelled by closing the client from another thread).
                response = http_client.request(
                    method,
                    url,
                    json=json,
                    params=params,
                )
            else:
                response = httpx.request(
                    method,
                    url,
                    json=json,
                    params=params,
                    timeout=_DEFAULT_TIMEOUT,
                )
        except httpx.HTTPError as exc:
            raise RuntimeError(f"Request to {path} failed: {exc}") from exc

        if response.status_code >= 400:
            raise RuntimeError(self._format_error(response))
        if response.status_code == 204 or not response.content:
            return None
        return response.json()

    @staticmethod
    def _format_error(response: httpx.Response) -> str:
        detail: Any = response.text
        try:
            payload = response.json()
            # Backend AppError responses use the key "message".
            # FastAPI/Pydantic validation errors use "detail".
            detail = payload.get("message") or payload.get("detail") or str(payload)
        except ValueError:
            pass
        return f"API error {response.status_code}: {detail}"

    # -- health ----------------------------------------------------------

    def health(self) -> dict[str, Any]:
        """Return backend health status."""
        return self._request("GET", "/health")

    # -- chat ------------------------------------------------------------

    def chat(
        self,
        message: str,
        history: list[dict[str, str]],
        image_b64: str | None = None,
        top_k: int = 10,
        http_client: httpx.Client | None = None,
    ) -> dict[str, Any]:
        """Send a chat message (with optional history and screenshot).

        When ``http_client`` is provided the request runs on that client, so a
        caller can cancel an in-flight request by closing the client.
        """
        return self._request(
            "POST",
            "/api/v1/chat",
            json={
                "message": message,
                "history": history,
                "image_b64": image_b64,
                "top_k": top_k,
            },
            http_client=http_client,
        )

    def chat_stream(
        self,
        message: str,
        history: list[dict[str, str]],
        image_b64: str | None = None,
        top_k: int = 10,
        http_client: httpx.Client | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Stream a chat response, yielding parsed SSE event dicts.

        Yields events in this order:

        * ``{"type": "meta", "citations": [...], "confidence": float, "fallback_used": bool}``
        * ``{"type": "token", "text": str}``  (one per LLM fragment)
        * ``{"type": "error", "message": str}``  (only on generation failure)
        * ``{"type": "done"}``

        When ``http_client`` is provided the stream runs on that client; closing
        the client from another thread cancels the in-flight request.
        """
        url = f"{self._base_url}/api/v1/chat/stream"
        payload: dict[str, Any] = {
            "message": message,
            "history": history,
            "image_b64": image_b64,
            "top_k": top_k,
        }
        own_client = http_client is None
        client: httpx.Client = http_client or httpx.Client(
            timeout=_DEFAULT_TIMEOUT
        )
        try:
            with client.stream("POST", url, json=payload) as response:
                if response.status_code >= 400:
                    response.read()
                    raise RuntimeError(self._format_error(response))
                for line in response.iter_lines():
                    if not line.startswith("data: "):
                        continue
                    data_str = line[6:]  # strip "data: " prefix
                    if not data_str:
                        continue
                    try:
                        yield _json.loads(data_str)
                    except ValueError:
                        continue
        except httpx.HTTPError as exc:
            raise RuntimeError(
                f"Stream request to /api/v1/chat/stream failed: {exc}"
            ) from exc
        finally:
            if own_client:
                client.close()
