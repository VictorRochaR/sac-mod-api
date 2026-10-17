import math
import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable

from app.domain.errors import RateLimited


class SlidingWindowLimiter:
    """In-process limiter per key. Swap for a Redis-backed one when running several replicas."""

    def __init__(self, limit_per_minute: int, clock: Callable[[], float] = time.monotonic):
        self._limit = limit_per_minute
        self._window = 60.0
        self._clock = clock
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str) -> None:
        if self._limit <= 0:
            return
        now = self._clock()
        with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] >= self._window:
                hits.popleft()
            if len(hits) >= self._limit:
                raise RateLimited(max(1, math.ceil(self._window - (now - hits[0]))))
            hits.append(now)
