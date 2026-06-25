"""Failed event domain entity (dead-letter)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class FailedEvent:
    """Immutable representation of a dead-letter event."""

    id: int
    event_type: str
    payload: str
    error_message: str
    retry_count: int
    max_retries: int
    first_failed_at: datetime
    last_failed_at: datetime
    resolved: bool
    resolved_at: datetime | None
