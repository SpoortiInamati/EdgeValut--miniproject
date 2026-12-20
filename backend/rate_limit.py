"""Thread-safe in-memory sliding-window rate limiter for auth endpoints."""

import os
import threading
import time
from collections import deque
from typing import Deque, Dict

from fastapi import HTTPException, Request, status


class SlidingWindowRateLimiter:
    """Limits requests per client key within a rolling time window."""

    def __init__(self, max_requests: int = 20, window_seconds: float = 60.0) -> None:
        self.max_requests = max(1, int(max_requests))
        self.window_seconds = max(1.0, float(window_seconds))
        self._lock = threading.Lock()
        self._buckets: Dict[str, Deque[float]] = {}

    def allow(self, key: str, now: float | None = None) -> bool:
        ts = time.monotonic() if now is None else now
        cutoff = ts - self.window_seconds
        with self._lock:
            dq = self._buckets.setdefault(key, deque())
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= self.max_requests:
                return False
            dq.append(ts)
            # Periodic cleanup to bound memory when many distinct IPs appear.
            if len(self._buckets) > 4096:
                stale = [k for k, v in self._buckets.items() if not v or v[-1] <= cutoff]
                for k in stale:
                    del self._buckets[k]
            return True

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


_DEFAULT_LIMIT = int(os.getenv("EDGEVAULT_AUTH_RATE_LIMIT", "20"))
auth_rate_limiter = SlidingWindowRateLimiter(max_requests=_DEFAULT_LIMIT, window_seconds=60.0)


def enforce_auth_rate_limit(request: Request) -> None:
    """FastAPI dependency rejecting excessive auth attempts with HTTP 429."""
    forwarded = request.headers.get("x-forwarded-for", "")
    client_ip = (
        forwarded.split(",")[0].strip()
        if forwarded
        else (request.client.host if request.client else "unknown")
    )
    if not auth_rate_limiter.allow(client_ip):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many authentication attempts. Please try again in a minute.",
        )
