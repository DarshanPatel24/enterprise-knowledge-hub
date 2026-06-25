"""Unit tests for the SQL <-> Qdrant reconciliation job."""

from __future__ import annotations

from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pytest

from app.config import Settings
from app.jobs import reconciliation_jobs


@pytest.fixture
def settings() -> Settings:
    return Settings()


@contextmanager
def _fake_session_scope():
    yield MagicMock()


def _run(settings: Settings, sql_ids: list[str], qdrant_ids: list[str]) -> MagicMock:
    vector_store = MagicMock()
    vector_store.list_all_ids.return_value = qdrant_ids
    chunk_repo = MagicMock()
    chunk_repo.list_all_ids.return_value = sql_ids
    with (
        patch.object(reconciliation_jobs, "session_scope", _fake_session_scope),
        patch.object(
            reconciliation_jobs, "ChunkRepository", return_value=chunk_repo
        ),
    ):
        reconciliation_jobs.reconcile_sql_qdrant(
            settings=settings, vector_store=vector_store
        )
    return vector_store


def test_orphan_vectors_are_deleted(settings: Settings) -> None:
    vector_store = _run(settings, sql_ids=["a", "b"], qdrant_ids=["a", "b", "c"])
    vector_store.delete_points.assert_called_once()
    deleted = vector_store.delete_points.call_args.args[0]
    assert deleted == ["c"]


def test_missing_vectors_are_not_deleted(settings: Settings) -> None:
    vector_store = _run(settings, sql_ids=["a", "b", "c"], qdrant_ids=["a"])
    vector_store.delete_points.assert_not_called()


def test_clean_state_no_deletion(settings: Settings) -> None:
    vector_store = _run(settings, sql_ids=["a", "b"], qdrant_ids=["a", "b"])
    vector_store.delete_points.assert_not_called()
