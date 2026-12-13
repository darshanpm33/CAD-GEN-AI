"""Thread-safe sliding-window rate limiter and API usage tracker."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Deque, Dict, Tuple


@dataclass
class RateLimitStatus:
    allowed: bool
    remaining: int
    retry_after_seconds: int = 0


class SlidingWindowLimiter:
    """In-memory sliding-window rate limiter keyed by user/session/action."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._events: Dict[str, Deque[float]] = defaultdict(deque)

    def check_and_record(self, key: str, max_requests: int, window_seconds: int) -> RateLimitStatus:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            q = self._events[key]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= max_requests:
                retry_after = max(1, int(q[0] + window_seconds - now) + 1)
                return RateLimitStatus(allowed=False, remaining=0, retry_after_seconds=retry_after)
            q.append(now)
            return RateLimitStatus(allowed=True, remaining=max(0, max_requests - len(q)), retry_after_seconds=0)

    def reset(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)


AUTH_RATE_LIMITER = SlidingWindowLimiter()
GEMINI_RATE_LIMITER = SlidingWindowLimiter()
EXPORT_RATE_LIMITER = SlidingWindowLimiter()
