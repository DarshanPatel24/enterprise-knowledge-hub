"""Local Ollama client for grounded answer generation.

Thin synchronous wrapper over the Ollama HTTP API. All inference is local; no
content leaves the host. Transport and protocol failures are surfaced as typed
infrastructure errors so callers never see raw httpx exceptions.
"""

from __future__ import annotations

import json as _json
from collections.abc import Iterator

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
        temperature: float | None = 0.1,
        top_p: float | None = 0.9,
        top_k: int | None = 40,
        num_predict: int | None = 2048,
        repeat_penalty: float | None = 1.1,
        seed: int | None = -1,
        keep_alive: str = "30m",
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout_seconds
        self._max_retry_attempts = max_retry_attempts
        self._retry_base_delay = retry_base_delay
        # How long Ollama keeps the model resident after a request. Keeping it
        # loaded avoids the multi-second (vision: tens of seconds) reload cost
        # on the next request, which is the dominant source of chat latency.
        self._keep_alive = keep_alive
        # Ollama generation options applied to every request. A low temperature
        # keeps answers factual and grounded for enterprise RAG.
        options: dict[str, float | int | None] = {
            "temperature": temperature,
            "top_p": top_p,
            "top_k": top_k,
            "num_predict": num_predict,
            "repeat_penalty": repeat_penalty,
            "seed": seed,
        }
        self._options: dict[str, float | int] = {
            k: v for k, v in options.items() if v is not None
        }

    def _keep_alive_value(self) -> str | int:
        """Return keep_alive as the type Ollama expects.

        Ollama accepts duration strings ("30m", "5h") or integer seconds
        (0, -1).  When the configured value is a bare integer string such as
        "-1" or "0" it must be sent as a JSON number; otherwise Ollama rejects
        the request with 'time: missing unit in duration'.
        """
        try:
            return int(self._keep_alive)
        except ValueError:
            return self._keep_alive

    def complete(self, prompt: str) -> str:
        """Generate a completion for the prompt via Ollama (non-streaming)."""
        payload = {
            "model": self._model,
            "prompt": prompt,
            "stream": False,
            "keep_alive": self._keep_alive_value(),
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
            "keep_alive": self._keep_alive_value(),
            "options": self._options,
        }
        return self._generate(payload, operation="ollama_complete_multimodal")

    # -- streaming variants ----------------------------------------------

    def stream_generate(self, prompt: str) -> Iterator[str]:
        """Generate a completion and yield tokens as they arrive (streaming)."""
        payload = {
            "model": self._model,
            "prompt": prompt,
            "stream": True,
            "keep_alive": self._keep_alive_value(),
            "options": self._options,
        }
        yield from self._stream(payload, operation="ollama_stream_generate")

    def stream_generate_multimodal(
        self, prompt: str, images: list[str]
    ) -> Iterator[str]:
        """Generate a multimodal completion and yield tokens as they arrive."""
        payload = {
            "model": self._model,
            "prompt": prompt,
            "images": images,
            "stream": True,
            "keep_alive": self._keep_alive_value(),
            "options": self._options,
        }
        yield from self._stream(payload, operation="ollama_stream_multimodal")

    def _stream(self, payload: dict[str, object], *, operation: str) -> Iterator[str]:
        """POST to ``/api/generate`` with ``stream=True`` and yield tokens.

        Each NDJSON line emitted by Ollama contains a ``response`` field with
        the next token fragment and a ``done`` flag.  Errors are surfaced as
        typed exceptions matching the non-streaming path; no retry is applied
        because partial output has already been yielded.
        """
        url = f"{self._base_url}/api/generate"
        logger.info(operation, model=self._model)
        try:
            with httpx.stream(
                "POST", url, json=payload, timeout=self._timeout
            ) as response:
                if response.status_code >= 400:
                    # Read the body so we can surface the error message.
                    response.read()
                    try:
                        ollama_error = str(
                            response.json().get("error", response.text)
                        )
                    except ValueError:
                        ollama_error = response.text
                    lowered = ollama_error.lower()
                    if "not found" in lowered or "pull" in lowered:
                        message = (
                            "Ollama model not available \u2014 pull it first: "
                            f"`ollama pull {self._model}`"
                        )
                    else:
                        message = (
                            f"Ollama rejected the request: {ollama_error}"
                        )
                    raise ValidationError(
                        message,
                        details=f"status={response.status_code}",
                    )
                for line in response.iter_lines():
                    if not line:
                        continue
                    try:
                        data = _json.loads(line)
                    except ValueError:
                        continue
                    token = data.get("response", "")
                    if token:
                        yield token
                    if data.get("done"):
                        break
        except (ValidationError, InfrastructureError):
            raise
        except httpx.HTTPError as exc:
            raise InfrastructureError(
                "Ollama streaming request failed", details=str(exc)
            ) from exc

    def _generate(self, payload: dict[str, object], *, operation: str) -> str:
        """POST to ``/api/generate`` with transient-only retry.

        A 4xx response (e.g. an image Ollama cannot decode) is a permanent
        client error: it is surfaced immediately as a ``ValidationError`` and
        never retried. Timeouts, connection failures, and 5xx responses are
        transient and retried with backoff as ``InfrastructureError``.
        """
        url = f"{self._base_url}/api/generate"

        def _call() -> str:
            try:
                response = httpx.post(url, json=payload, timeout=self._timeout)
                if response.status_code == 400:
                    raise ValidationError(
                        f"Ollama rejected the request ({response.status_code}): {response.text}"
                    )
                response.raise_for_status()
                data = response.json()
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                if 400 <= status < 500:
                    # Preserve Ollama's actual error text instead of masking it.
                    try:
                        ollama_error = str(
                            exc.response.json().get("error", exc.response.text)
                        )
                    except ValueError:
                        ollama_error = exc.response.text
                    lowered = ollama_error.lower()
                    if "not found" in lowered or "pull" in lowered:
                        message = (
                            "Ollama model not available \u2014 pull it first: "
                            f"`ollama pull {self._model}`"
                        )
                    else:
                        message = (
                            f"Ollama rejected the request: {ollama_error}"
                        )
                    raise ValidationError(
                        message,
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
            operation=operation,
        )

    def health_check(self) -> bool:
        """Return True if the Ollama runtime is reachable."""
        try:
            response = httpx.get(f"{self._base_url}/api/tags", timeout=5)
            return response.status_code == 200
        except httpx.HTTPError as exc:  # noqa: BLE001 - surfaced as health status
            logger.warning("ollama_health_failed", error=str(exc))
            return False
