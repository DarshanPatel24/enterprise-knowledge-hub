"""Unit tests for the exponential backoff retry utility."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.core.exceptions import InfrastructureError
from app.core.retry import retry_with_backoff


def test_succeeds_on_first_attempt() -> None:
    fn = MagicMock(return_value="ok")
    result = retry_with_backoff(fn, max_attempts=3, base_delay=0.0, operation="test")
    assert result == "ok"
    fn.assert_called_once()


def test_succeeds_on_third_attempt() -> None:
    side_effects = [InfrastructureError("fail"), InfrastructureError("fail"), "ok"]
    fn = MagicMock(side_effect=side_effects)

    with patch("app.core.retry.time.sleep"):
        result = retry_with_backoff(
            fn,
            max_attempts=3,
            base_delay=0.01,
            exceptions=(InfrastructureError,),
            operation="test",
        )

    assert result == "ok"
    assert fn.call_count == 3


def test_raises_after_all_attempts_exhausted() -> None:
    fn = MagicMock(side_effect=InfrastructureError("persistent"))

    with patch("app.core.retry.time.sleep"):
        with pytest.raises(InfrastructureError, match="persistent"):
            retry_with_backoff(
                fn,
                max_attempts=3,
                base_delay=0.01,
                exceptions=(InfrastructureError,),
                operation="test",
            )

    assert fn.call_count == 3


def test_non_matching_exception_propagates_immediately() -> None:
    fn = MagicMock(side_effect=ValueError("bad input"))

    with patch("app.core.retry.time.sleep"):
        with pytest.raises(ValueError, match="bad input"):
            retry_with_backoff(
                fn,
                max_attempts=3,
                base_delay=0.01,
                exceptions=(InfrastructureError,),
                operation="test",
            )

    fn.assert_called_once()
