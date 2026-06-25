"""Qdrant client provisioning for the local standalone vector store."""

from __future__ import annotations

from qdrant_client import QdrantClient

from app.config import Settings, get_settings
from app.core.exceptions import InfrastructureError
from app.core.logger import get_logger

logger = get_logger(__name__)

_client: QdrantClient | None = None


def init_qdrant(settings: Settings | None = None) -> QdrantClient:
    """Initialize (once) and return the global Qdrant client."""
    global _client
    if _client is None:
        settings = settings or get_settings()
        _client = QdrantClient(host=settings.qdrant_host, port=settings.qdrant_port)
        logger.info(
            "qdrant_client_initialized",
            host=settings.qdrant_host,
            port=settings.qdrant_port,
        )
    return _client


def get_qdrant() -> QdrantClient:
    """Return the Qdrant client, initializing it if needed."""
    if _client is None:
        return init_qdrant()
    return _client


def check_connectivity() -> bool:
    """Return True if Qdrant responds to a collections listing."""
    try:
        client = get_qdrant()
        client.get_collections()
        return True
    except Exception as exc:  # noqa: BLE001 - surfaced as health status
        logger.warning("qdrant_connectivity_failed", error=str(exc))
        raise InfrastructureError("Qdrant connectivity check failed", details=str(exc)) from exc


def dispose_qdrant() -> None:
    """Close the Qdrant client and reset module state (used on shutdown)."""
    global _client
    if _client is not None:
        _client.close()
        _client = None
        logger.info("qdrant_client_disposed")
