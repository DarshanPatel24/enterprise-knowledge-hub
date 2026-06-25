"""Identity resolution helpers.

On the deployment VM the application runs behind Windows-integrated
authentication, so the authenticated principal is provided by the host/proxy
via a request header. This module centralizes extraction of that principal.

In development, a configurable fallback header is used. No passwords are
handled here; only an already-authenticated principal identifier is read.
"""

from __future__ import annotations

from dataclasses import dataclass

# Header set by the authenticating reverse proxy / IIS in production.
PRINCIPAL_HEADER = "X-Authenticated-User"
SID_HEADER = "X-Authenticated-Sid"


@dataclass(frozen=True)
class Principal:
    """An already-authenticated caller identity."""

    username: str
    windows_sid: str | None


def extract_principal(headers: dict[str, str]) -> Principal | None:
    """Extract the authenticated principal from request headers, or None."""
    username = headers.get(PRINCIPAL_HEADER) or headers.get(PRINCIPAL_HEADER.lower())
    if not username:
        return None
    sid = headers.get(SID_HEADER) or headers.get(SID_HEADER.lower())
    return Principal(username=username, windows_sid=sid)
