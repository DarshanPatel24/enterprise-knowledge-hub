"""Unit tests for principal extraction from request headers."""

from __future__ import annotations

from app.core.security import (
    PRINCIPAL_HEADER,
    SID_HEADER,
    Principal,
    extract_principal,
)


def test_extract_principal_returns_principal_when_header_present() -> None:
    principal = extract_principal({PRINCIPAL_HEADER: "alice", SID_HEADER: "S-1-5"})
    assert principal == Principal(username="alice", windows_sid="S-1-5")


def test_extract_principal_returns_none_when_header_missing() -> None:
    assert extract_principal({}) is None


def test_extract_principal_without_sid_has_none_sid() -> None:
    principal = extract_principal({PRINCIPAL_HEADER: "bob"})
    assert principal is not None
    assert principal.username == "bob"
    assert principal.windows_sid is None
