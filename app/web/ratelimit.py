"""Dependency-free, in-memory per-IP rate limiter (sliding window).

Suitable for the single-process app server this project ships with. State is
per-process (resets on restart), which is the right trade-off for abuse
protection — the persistent monthly *budget* cap (token cost) is enforced
separately in the chat layer.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from ..config import settings

_lock = threading.Lock()
_hits: dict[str, deque] = defaultdict(deque)
_bucket_windows: dict[str, int] = {}
_last_gc = 0.0


def _limits() -> list[tuple[int, int]]:
    """(max_requests, window_seconds) pairs; windows with max<=0 are ignored."""
    return [(settings.RATE_LIMIT_PER_MIN, 60),
            (settings.RATE_LIMIT_PER_HOUR, 3600),
            (settings.RATE_LIMIT_PER_DAY, 86400)]


def allow(ip: str, *, limits: list[tuple[int, int]] | None = None) -> bool:
    """Record a hit for ``ip`` and return False if any window is exceeded."""
    global _last_gc
    limits = [(n, w) for n, w in (_limits() if limits is None else limits) if n > 0]
    if not limits:
        return True
    now = time.time()
    max_window = max(w for _, w in limits)
    with _lock:
        _bucket_windows[ip] = max(max_window, _bucket_windows.get(ip, 0))
        dq = _hits[ip]
        cutoff = now - max_window
        while dq and dq[0] < cutoff:
            dq.popleft()
        for max_n, window in limits:
            start = now - window
            if sum(1 for ts in dq if ts >= start) >= max_n:
                return False
        dq.append(now)
        # Opportunistic GC so idle IPs don't leak memory.
        if now - _last_gc > 600:
            _last_gc = now
            for k in [k for k, d in _hits.items()
                      if not d or d[-1] < now - _bucket_windows.get(k, max_window)]:
                _hits.pop(k, None)
                _bucket_windows.pop(k, None)
        return True


def client_ip() -> str:
    from flask import request
    # ProxyFix normalizes this only when the operator explicitly trusts a proxy.
    # Never re-parse attacker-controlled raw forwarding headers here.
    return request.remote_addr or "unknown"
