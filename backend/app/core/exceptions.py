"""Typed exception hierarchy for explicit error domains.

Mapping to HTTP responses is handled centrally in the API layer so that
services and repositories raise meaningful, typed errors without knowing
about transport concerns.
"""

from __future__ import annotations


class AppError(Exception):
    """Base class for all application errors."""

    def __init__(self, message: str, *, details: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details


class ValidationError(AppError):
    """Raised when input fails domain or boundary validation."""


class NotFoundError(AppError):
    """Raised when a requested resource does not exist."""


class SecurityError(AppError):
    """Raised when an action violates access-control rules."""


class RepositoryError(AppError):
    """Raised when a persistence operation fails."""


class InfrastructureError(AppError):
    """Raised when an external dependency (SQL, Qdrant, Ollama) fails."""
