"""Website source repository: persistence for crawl sources."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.data.sql.models import WebsiteSourceModel
from app.domain.website_source import WebsiteSource


class WebsiteSourceRepository:
    """Read/write access to website crawl source records."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_id(self, source_id: int) -> WebsiteSource | None:
        """Return a website source by primary key, or None."""
        model = self._session.get(WebsiteSourceModel, source_id)
        return self._to_domain(model) if model else None

    def get_by_base_url(self, base_url: str) -> WebsiteSource | None:
        """Return a website source by base URL, or None."""
        stmt = select(WebsiteSourceModel).where(WebsiteSourceModel.base_url == base_url)
        model = self._session.execute(stmt).scalar_one_or_none()
        return self._to_domain(model) if model else None

    def list_all(self) -> list[WebsiteSource]:
        """Return all website sources."""
        models = self._session.execute(select(WebsiteSourceModel)).scalars().all()
        return [self._to_domain(m) for m in models]

    def list_enabled(self) -> list[WebsiteSource]:
        """Return all enabled website sources."""
        stmt = select(WebsiteSourceModel).where(WebsiteSourceModel.enabled.is_(True))
        models = self._session.execute(stmt).scalars().all()
        return [self._to_domain(m) for m in models]

    def create(
        self,
        *,
        base_url: str,
        allowed_depth: int,
        crawl_frequency: str | None = None,
    ) -> WebsiteSource:
        """Insert a new website source and return the persisted entity."""
        model = WebsiteSourceModel(
            base_url=base_url,
            allowed_depth=allowed_depth,
            enabled=True,
            crawl_frequency=crawl_frequency,
        )
        self._session.add(model)
        self._session.flush()
        return self._to_domain(model)

    def update_last_crawled(self, source_id: int, timestamp: datetime) -> None:
        """Record the most recent successful crawl time."""
        model = self._session.get(WebsiteSourceModel, source_id)
        if model is not None:
            model.last_crawled_at = timestamp
            self._session.flush()

    def update_allowed_depth(self, source_id: int, allowed_depth: int) -> bool:
        """Update the crawl depth for an existing source.

        Used by the offline ingestion manifest to reconcile a changed ``depth:``
        value into an already-registered source. Returns True when the stored
        value actually changed, False when it was already current or the source
        does not exist.
        """
        model = self._session.get(WebsiteSourceModel, source_id)
        if model is None or model.allowed_depth == allowed_depth:
            return False
        model.allowed_depth = allowed_depth
        self._session.flush()
        return True

    def delete(self, source_id: int) -> None:
        """Remove a website source record."""
        model = self._session.get(WebsiteSourceModel, source_id)
        if model is not None:
            self._session.delete(model)
            self._session.flush()

    def _to_domain(self, model: WebsiteSourceModel) -> WebsiteSource:
        return WebsiteSource(
            id=model.id,
            base_url=model.base_url,
            allowed_depth=model.allowed_depth,
            enabled=model.enabled,
            crawl_frequency=model.crawl_frequency,
            last_crawled_at=model.last_crawled_at,
        )
