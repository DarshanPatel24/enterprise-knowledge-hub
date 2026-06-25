"""Idempotent seed of approved enterprise website sources.

Registers the approved Hexagon documentation portals as crawl sources. Safe to
run multiple times: existing sources (matched by base_url) are not duplicated.

Usage (from backend/):
    python -m scripts.seed_websites
"""

from __future__ import annotations

import sys
from pathlib import Path

# Allow running as a script from the backend directory.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.logger import configure_logging, get_logger  # noqa: E402
from app.data.sql.connection import session_scope  # noqa: E402
from app.data.sql.models import WebsiteSourceModel  # noqa: E402

logger = get_logger(__name__)

APPROVED_WEBSITES: tuple[str, ...] = (
    "https://docs.hexagonali.com/p/PASOTI",
    "https://docs.hexagonali.com/p/PASDashboard",
    "https://docs.hexagonali.com/p/PASICS",
    "https://docs.hexagonali.com/p/PASPSI",
)

DEFAULT_DEPTH = 3
DEFAULT_FREQUENCY = "daily"


def seed_websites() -> None:
    """Create approved website sources if they do not already exist."""
    with session_scope() as session:
        for base_url in APPROVED_WEBSITES:
            existing = (
                session.query(WebsiteSourceModel)
                .filter_by(base_url=base_url)
                .one_or_none()
            )
            if existing is None:
                session.add(
                    WebsiteSourceModel(
                        base_url=base_url,
                        allowed_depth=DEFAULT_DEPTH,
                        enabled=True,
                        crawl_frequency=DEFAULT_FREQUENCY,
                    )
                )
                logger.info("website_source_created", base_url=base_url)


if __name__ == "__main__":
    configure_logging()
    seed_websites()
    logger.info("seed_websites_complete")
