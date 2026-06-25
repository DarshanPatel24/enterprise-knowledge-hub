"""Dead-letter repository: persist and resolve failed job events.

Provides append-only writes for events that exhaust all retry attempts, and
read access for the admin API to surface and manage them. All queries are
parameterised; no raw SQL string concatenation.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.data.sql.models import FailedEventModel
from app.domain.failed_event import FailedEvent


class FailedEventRepository:
    """Persistence layer for the dead-letter (FailedEvents) table."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def create(
        self,
        event_type: str,
        payload_json: str,
        error_message: str,
        max_retries: int = 3,
    ) -> int:
        """Persist a new failed event and return its id."""
        model = FailedEventModel(
            event_type=event_type,
            payload=payload_json,
            error_message=error_message[:2000],
            retry_count=0,
            max_retries=max_retries,
            first_failed_at=datetime.now(UTC),
            last_failed_at=datetime.now(UTC),
            resolved=False,
            resolved_at=None,
        )
        self._session.add(model)
        self._session.flush()
        return model.id  # type: ignore[return-value]

    def list_unresolved(self, limit: int = 100) -> list[FailedEvent]:
        """Return unresolved failed events, oldest first."""
        stmt = (
            select(FailedEventModel)
            .where(FailedEventModel.resolved == False)  # noqa: E712
            .order_by(FailedEventModel.first_failed_at.asc())
            .limit(limit)
        )
        models = self._session.execute(stmt).scalars().all()
        return [self._to_domain(m) for m in models]

    def list_all(self, limit: int = 100) -> list[FailedEvent]:
        """Return all failed events (resolved and unresolved), newest first."""
        stmt = (
            select(FailedEventModel)
            .order_by(FailedEventModel.first_failed_at.desc())
            .limit(limit)
        )
        models = self._session.execute(stmt).scalars().all()
        return [self._to_domain(m) for m in models]

    def get_by_id(self, event_id: int) -> FailedEvent | None:
        """Return a single failed event by id."""
        model = self._session.get(FailedEventModel, event_id)
        return self._to_domain(model) if model else None

    def increment_retry(self, event_id: int) -> None:
        """Increment retry_count and update last_failed_at."""
        self._session.execute(
            update(FailedEventModel)
            .where(FailedEventModel.id == event_id)
            .values(
                retry_count=FailedEventModel.retry_count + 1,
                last_failed_at=datetime.now(UTC),
            )
        )
        self._session.flush()

    def mark_resolved(self, event_id: int) -> None:
        """Mark a failed event as resolved."""
        self._session.execute(
            update(FailedEventModel)
            .where(FailedEventModel.id == event_id)
            .values(resolved=True, resolved_at=datetime.now(UTC))
        )
        self._session.flush()

    def delete_resolved_before(self, cutoff: datetime) -> int:
        """Hard-delete resolved events older than ``cutoff``; returns count."""
        stmt = select(FailedEventModel).where(
            FailedEventModel.resolved == True,  # noqa: E712
            FailedEventModel.resolved_at < cutoff,
        )
        rows = self._session.execute(stmt).scalars().all()
        for row in rows:
            self._session.delete(row)
        self._session.flush()
        return len(rows)

    def _to_domain(self, model: FailedEventModel) -> FailedEvent:
        return FailedEvent(
            id=model.id,
            event_type=model.event_type,
            payload=model.payload,
            error_message=model.error_message,
            retry_count=model.retry_count,
            max_retries=model.max_retries,
            first_failed_at=model.first_failed_at,
            last_failed_at=model.last_failed_at,
            resolved=model.resolved,
            resolved_at=model.resolved_at,
        )
