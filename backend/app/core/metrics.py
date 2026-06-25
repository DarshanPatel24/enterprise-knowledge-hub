"""In-process metrics collector.

Thread-safe, singleton-style counter store that is cheap to read at runtime.
Exposes a ``get_snapshot()`` dict consumed by the /admin/metrics endpoint.
No external dependencies (no Prometheus, no StatsD).
"""

from __future__ import annotations

import threading
from typing import Final

# Canonical metric names — keep in sync with AdminMetricsResponse schema
INGESTION_TOTAL: Final = "ingestion_total"
INGESTION_SUCCEEDED: Final = "ingestion_succeeded"
INGESTION_FAILED: Final = "ingestion_failed"
SEARCH_TOTAL: Final = "search_total"
SEARCH_FALLBACK: Final = "search_fallback"
CRAWL_TOTAL: Final = "crawl_total"
CRAWL_SUCCEEDED: Final = "crawl_succeeded"
CRAWL_FAILED: Final = "crawl_failed"
RETRY_TOTAL: Final = "retry_total"

_ALL_METRICS: Final = (
    INGESTION_TOTAL,
    INGESTION_SUCCEEDED,
    INGESTION_FAILED,
    SEARCH_TOTAL,
    SEARCH_FALLBACK,
    CRAWL_TOTAL,
    CRAWL_SUCCEEDED,
    CRAWL_FAILED,
    RETRY_TOTAL,
)


class MetricsCollector:
    """Thread-safe in-process counter store."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[str, int] = {k: 0 for k in _ALL_METRICS}

    def increment(self, metric: str, amount: int = 1) -> None:
        """Increment a named counter by *amount* (default 1)."""
        with self._lock:
            if metric in self._counters:
                self._counters[metric] += amount
            # Unknown metrics are silently ignored to avoid crashing hot paths.

    def get_snapshot(self) -> dict[str, int]:
        """Return a copy of all counters at this point in time."""
        with self._lock:
            return dict(self._counters)

    def reset(self) -> None:
        """Reset all counters to zero. Intended for tests only."""
        with self._lock:
            for k in self._counters:
                self._counters[k] = 0
