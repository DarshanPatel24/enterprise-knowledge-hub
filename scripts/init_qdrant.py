"""Initialize the Qdrant collection for BGE-M3 chunk vectors.

Creates the configured collection with the correct vector dimension and
payload indexes for security/metadata pre-filtering. Idempotent.

Usage (from backend/):
    python -m scripts.init_qdrant
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.logger import configure_logging, get_logger  # noqa: E402
from app.data.vector.qdrant_client import get_qdrant  # noqa: E402
from app.data.vector.vector_store import VectorStore  # noqa: E402

logger = get_logger(__name__)


def init_collection() -> None:
    """Ensure the Qdrant collection and payload indexes exist."""
    store = VectorStore(client=get_qdrant())
    store.ensure_collection()
    logger.info("qdrant_init_complete")


if __name__ == "__main__":
    configure_logging()
    init_collection()
