from __future__ import annotations

import time

import pytest

from app.ratelimit import SlidingWindowRateLimiter


def test_rate_limiter_allows_up_to_limit() -> None:
    limiter = SlidingWindowRateLimiter(limit=2, window_seconds=60)
    assert limiter.allow("ip") is True
    assert limiter.allow("ip") is True
    assert limiter.allow("ip") is False
    assert limiter.allow("otra") is True


def test_rate_limiter_expires_old_hits(monkeypatch: pytest.MonkeyPatch) -> None:
    limiter = SlidingWindowRateLimiter(limit=1, window_seconds=10)
    now = [100.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    assert limiter.allow("ip") is True
    assert limiter.allow("ip") is False
    now[0] += 11
    assert limiter.allow("ip") is True


def test_rate_limiter_disabled_and_validation() -> None:
    limiter = SlidingWindowRateLimiter(limit=0)
    assert all(limiter.allow("ip") for _ in range(100))
    with pytest.raises(ValueError):
        SlidingWindowRateLimiter(limit=-1)
    with pytest.raises(ValueError):
        SlidingWindowRateLimiter(limit=1, window_seconds=0)
