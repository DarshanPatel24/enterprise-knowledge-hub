"""Unit tests for the MetricsCollector."""

from __future__ import annotations

import threading

from app.core.metrics import (
    INGESTION_FAILED,
    INGESTION_SUCCEEDED,
    INGESTION_TOTAL,
    SEARCH_FALLBACK,
    SEARCH_TOTAL,
    MetricsCollector,
)


def test_initial_snapshot_all_zero() -> None:
    collector = MetricsCollector()
    snapshot = collector.get_snapshot()
    assert snapshot[INGESTION_TOTAL] == 0
    assert snapshot[SEARCH_TOTAL] == 0
    assert snapshot[SEARCH_FALLBACK] == 0


def test_increment_and_reset() -> None:
    collector = MetricsCollector()
    collector.increment(INGESTION_TOTAL)
    collector.increment(INGESTION_SUCCEEDED)
    collector.increment(INGESTION_FAILED)
    snapshot = collector.get_snapshot()
    assert snapshot[INGESTION_TOTAL] == 1
    assert snapshot[INGESTION_SUCCEEDED] == 1
    assert snapshot[INGESTION_FAILED] == 1

    collector.reset()
    assert collector.get_snapshot()[INGESTION_TOTAL] == 0


def test_concurrent_increments_thread_safe() -> None:
    """Multiple threads incrementing the same counter must not lose updates."""
    collector = MetricsCollector()
    n_threads = 50
    increments_each = 100

    def _bump() -> None:
        for _ in range(increments_each):
            collector.increment(SEARCH_TOTAL)

    threads = [threading.Thread(target=_bump) for _ in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert collector.get_snapshot()[SEARCH_TOTAL] == n_threads * increments_each
