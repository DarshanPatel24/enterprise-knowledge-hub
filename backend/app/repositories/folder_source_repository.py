"""Folder source repository: persistence for monitored folder sources."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.data.sql.models import FolderSourceModel
from app.domain.folder_source import FolderSource


class FolderSourceRepository:
    """Read/write access to monitored folder source records."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_id(self, source_id: int) -> FolderSource | None:
        """Return a folder source by primary key, or None."""
        model = self._session.get(FolderSourceModel, source_id)
        return self._to_domain(model) if model else None

    def get_by_path(self, path: str) -> FolderSource | None:
        """Return a folder source by path, or None."""
        stmt = select(FolderSourceModel).where(FolderSourceModel.path == path)
        model = self._session.execute(stmt).scalar_one_or_none()
        return self._to_domain(model) if model else None

    def list_all(self) -> list[FolderSource]:
        """Return all folder sources."""
        models = self._session.execute(select(FolderSourceModel)).scalars().all()
        return [self._to_domain(m) for m in models]

    def list_enabled(self) -> list[FolderSource]:
        """Return all enabled folder sources."""
        stmt = select(FolderSourceModel).where(FolderSourceModel.enabled.is_(True))
        models = self._session.execute(stmt).scalars().all()
        return [self._to_domain(m) for m in models]

    def create(
        self, *, path: str, crawl_frequency: str | None = None
    ) -> FolderSource:
        """Insert a new folder source and return the persisted entity."""
        model = FolderSourceModel(
            path=path,
            enabled=True,
            crawl_frequency=crawl_frequency,
        )
        self._session.add(model)
        self._session.flush()
        return self._to_domain(model)

    def update_last_crawled(self, source_id: int, timestamp: datetime) -> None:
        """Record the most recent successful scan time."""
        model = self._session.get(FolderSourceModel, source_id)
        if model is not None:
            model.last_crawled_at = timestamp
            self._session.flush()

    def delete(self, source_id: int) -> None:
        """Remove a folder source record."""
        model = self._session.get(FolderSourceModel, source_id)
        if model is not None:
            self._session.delete(model)
            self._session.flush()

    def _to_domain(self, model: FolderSourceModel) -> FolderSource:
        return FolderSource(
            id=model.id,
            path=model.path,
            enabled=model.enabled,
            crawl_frequency=model.crawl_frequency,
            last_crawled_at=model.last_crawled_at,
        )
