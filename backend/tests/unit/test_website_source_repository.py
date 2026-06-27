"""Unit tests for the website source repository.

An in-memory SQLite database verifies source registration and the manifest
reconciliation helper ``update_allowed_depth`` that keeps a stored crawl depth
in sync with an edited ``knowledge_sources.yaml``.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.data.sql.models import WebsiteSourceModel
from app.repositories.website_source_repository import WebsiteSourceRepository


@pytest.fixture
def session() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    WebsiteSourceModel.__table__.create(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    db = factory()
    try:
        yield db
    finally:
        db.close()


def test_create_persists_allowed_depth(session: Session) -> None:
    repo = WebsiteSourceRepository(session)

    source = repo.create(base_url="https://site.test/", allowed_depth=7)

    assert source.allowed_depth == 7
    assert repo.get_by_base_url("https://site.test/") is not None


def test_update_allowed_depth_changes_value(session: Session) -> None:
    repo = WebsiteSourceRepository(session)
    source = repo.create(base_url="https://site.test/", allowed_depth=2)

    changed = repo.update_allowed_depth(source.id, 9)

    assert changed is True
    reloaded = repo.get_by_id(source.id)
    assert reloaded is not None
    assert reloaded.allowed_depth == 9


def test_update_allowed_depth_noop_when_unchanged(session: Session) -> None:
    repo = WebsiteSourceRepository(session)
    source = repo.create(base_url="https://site.test/", allowed_depth=4)

    assert repo.update_allowed_depth(source.id, 4) is False


def test_update_allowed_depth_unknown_source_is_false(session: Session) -> None:
    repo = WebsiteSourceRepository(session)

    assert repo.update_allowed_depth(9999, 5) is False
