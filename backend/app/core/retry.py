"""Retry utility with exponential backoff and jitter.

Provides a simple callable-level retry wrapper for transient infrastructure
failures. Keeps the call-site intent explicit — callers decide which
operations are retryable rather than hiding it inside a decorator.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from typing import TypeVar

from app.core.logger import get_logger

logger = get_logger(__name__)

T = TypeVar("T")

_DEFAULT_EXCEPTIONS: tuple[type[Exception], ...] = (Exception,)


def retry_with_backoff(
    fn: Callable[[], T],
    *,
    max_attempts: int = 3,
    base_delay: float = 1.0,
    exceptions: tuple[type[Exception], ...] = _DEFAULT_EXCEPTIONS,
    operation: str = "operation",
) -> T:
    """Call ``fn`` up to ``max_attempts`` times, backing off exponentially.

    Delay between attempt n and n+1 is ``base_delay * 2**n`` seconds with
    ±20% random jitter. After exhausting all attempts the last exception is
    re-raised unchanged so callers always receive a typed error.

    Args:
        fn: Zero-argument callable to execute.
        max_attempts: Maximum number of total attempts (must be ≥ 1).
        base_delay: Starting delay in seconds before the first retry.
        exceptions: Exception types that trigger a retry; others propagate
            immediately.
        operation: Human-readable label used in log events.

    Returns:
        The return value of ``fn`` on the first successful call.

    Raises:
        The last exception raised by ``fn`` after all attempts are exhausted.
    """
    last_exc: Exception | None = None
    for attempt in range(max_attempts):
        try:
            return fn()
        except exceptions as exc:
            last_exc = exc
            if attempt == max_attempts - 1:
                break
            delay = base_delay * (2**attempt)
            jitter = delay * 0.2 * (2 * random.random() - 1)  # noqa: S311 - jitter, not security-sensitive
            sleep_for = max(0.0, delay + jitter)
            logger.warning(
                "retry_attempt",
                operation=operation,
                attempt=attempt + 1,
                max_attempts=max_attempts,
                delay=round(sleep_for, 3),
                error=str(exc),
            )
            time.sleep(sleep_for)

    raise last_exc  # type: ignore[misc]
