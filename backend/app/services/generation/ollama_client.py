"""Local Ollama client for grounded answer generation.

Thin synchronous wrapper over the Ollama HTTP API. All inference is local; no
content leaves the host. Transport and protocol failures are surfaced as typed
infrastructure errors so callers never see raw httpx exceptions.
"""

from __future__ import annotations

import httpx

from app.core.exceptions import InfrastructureError, ValidationError
from app.core.logger import get_logger
from app.core.retry import retry_with_backoff

logger = get_logger(__name__)


class OllamaClient:
    """Calls the local Ollama runtime for text completion."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        timeout_seconds: int = 120,
        max_retry_attempts: int = 3,
        retry_base_delay: float = 1.0,
<<<<<<< HEAD
        temperature: float = 0.1,
        top_p: float = 0.9,
        top_k: int = 40,
        num_predict: int = 2048,
        repeat_penalty: float = 1.1,
        seed: int = -1,
        keep_alive: str = "30m",
=======
>>>>>>> parent of 6ef4cb3 (updated the temperature, top P and top K parameter related configuration)
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout_seconds
        self._max_retry_attempts = max_retry_attempts
        self._retry_base_delay = retry_base_delay
<<<<<<< HEAD
        # How long Ollama keeps the model resident after a request. Keeping it
        # loaded avoids the multi-second (vision: tens of seconds) reload cost
        # on the next request, which is the dominant source of chat latency.
        self._keep_alive = keep_alive
        # Ollama generation options applied to every request. A low temperature
        # keeps answers factual and grounded for enterprise RAG.
        self._options: dict[str, float | int] = {
            "temperature": temperature,
            "top_p": top_p,
            "top_k": top_k,
            "num_predict": num_predict,
            "repeat_penalty": repeat_penalty,
            "seed": seed,
        }

    def complete(self, prompt: str) -> str:
        """Generate a completion for the prompt via Ollama (non-streaming)."""
        payload = {
            "model": self._model,
            "prompt": prompt,
            "stream": False,
            "keep_alive": self._keep_alive,
            "options": self._options,
        }
        return self._generate(payload, operation="ollama_complete")

    def complete_multimodal(self, prompt: str, images: list[str]) -> str:
        """Generate a completion for a prompt plus images via Ollama.

        ``images`` is a list of base64-encoded image strings (no data-URI
        prefix), as expected by the Ollama generate API. When ``images`` is
        empty this behaves like a text-only completion.
        """
        payload = {
            "model": self._model,
            "prompt": prompt,
            "images": images,
            "stream": False,
            "keep_alive": self._keep_alive,
            "options": self._options,
        }
        return self._generate(payload, operation="ollama_complete_multimodal")

    def _generate(self, payload: dict[str, object], *, operation: str) -> str:
        """POST to ``/api/generate`` with transient-only retry.

        A 4xx response (e.g. an image Ollama cannot decode) is a permanent
        client error: it is surfaced immediately as a ``ValidationError`` and
        never retried. Timeouts, connection failures, and 5xx responses are
        transient and retried with backoff as ``InfrastructureError``.
        """
        url = f"{self._base_url}/api/generate"
=======

    def complete(self, prompt: str) -> str:
        """Generate a completion for the prompt via Ollama (non-streaming)."""
        url = f"{self._base_url}/api/generate"
        payload = {"model": self._model, "prompt": prompt, "stream": False}
>>>>>>> parent of 6ef4cb3 (updated the temperature, top P and top K parameter related configuration)

        def _call() -> str:
            try:
                response = httpx.post(url, json=payload, timeout=self._timeout)
                response.raise_for_status()
                data = response.json()
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                if 400 <= status < 500:
                    raise ValidationError(
                        "Ollama rejected the request; check the attached image "
                        "or input and try again.",
                        details=f"status={status}",
                    ) from exc
                raise InfrastructureError(
                    "Ollama generation request failed", details=str(exc)
                ) from exc
            except httpx.HTTPError as exc:
                raise InfrastructureError(
                    "Ollama generation request failed", details=str(exc)
                ) from exc
            answer = data.get("response")
            if not isinstance(answer, str):
                raise InfrastructureError(
                    "Ollama response missing 'response' field",
                    details=f"keys={list(data)}",
                )
            return answer.strip()

        return retry_with_backoff(
            _call,
            max_attempts=self._max_retry_attempts,
            base_delay=self._retry_base_delay,
            exceptions=(InfrastructureError,),
<<<<<<< HEAD
            operation=operation,
=======
            operation="ollama_complete",
        )

    def complete_multimodal(self, prompt: str, images: list[str]) -> str:
        """Generate a completion for a prompt plus images via Ollama.

        ``images`` is a list of base64-encoded image strings (no data-URI
        prefix), as expected by the Ollama generate API. When ``images`` is
        empty this behaves like a text-only completion.
        """
        url = f"{self._base_url}/api/generate"
        payload = {
            "model": self._model,
            "prompt": prompt,
            "images": images,
            "stream": False,
        }

        def _call() -> str:
            try:
                response = httpx.post(url, json=payload, timeout=self._timeout)
                response.raise_for_status()
                data = response.json()
            except httpx.HTTPError as exc:
                raise InfrastructureError(
                    "Ollama multimodal generation request failed", details=str(exc)
                ) from exc
            answer = data.get("response")
            if not isinstance(answer, str):
                raise InfrastructureError(
                    "Ollama response missing 'response' field",
                    details=f"keys={list(data)}",
                )
            return answer.strip()

        return retry_with_backoff(
            _call,
            max_attempts=self._max_retry_attempts,
            base_delay=self._retry_base_delay,
            exceptions=(InfrastructureError,),
            operation="ollama_complete_multimodal",
>>>>>>> parent of 6ef4cb3 (updated the temperature, top P and top K parameter related configuration)
        )

    def health_check(self) -> bool:
        """Return True if the Ollama runtime is reachable."""
        try:
            response = httpx.get(f"{self._base_url}/api/tags", timeout=5)
            return response.status_code == 200
        except httpx.HTTPError as exc:  # noqa: BLE001 - surfaced as health status
            logger.warning("ollama_health_failed", error=str(exc))
            return False
