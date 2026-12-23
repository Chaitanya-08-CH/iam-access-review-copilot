"""Counts recent attempts in memory. This is enough for one web process."""

import time
from collections import deque
from collections.abc import Callable
from threading import Lock


class RateLimiter:
    def __init__(
        self, limit: int, window_seconds: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._limit = limit
        self._window = window_seconds
        self._clock = clock
        self._attempts: dict[str, deque[float]] = {}
        self._lock = Lock()

    def try_add(self, key: str) -> bool:
        """Count an attempt, or return False if the key is at its limit."""
        with self._lock:
            now = self._clock()
            self._forget_old(now)
            attempts = self._attempts.setdefault(key, deque())
            if len(attempts) >= self._limit:
                return False
            attempts.append(now)
            return True

    def take_back(self, key: str) -> None:
        """Remove the latest attempt, because it turned out not to count."""
        with self._lock:
            attempts = self._attempts.get(key)
            if attempts:
                attempts.pop()

    def clear(self, key: str) -> None:
        with self._lock:
            self._attempts.pop(key, None)

    def _forget_old(self, now: float) -> None:
        for key, attempts in list(self._attempts.items()):
            while attempts and attempts[0] <= now - self._window:
                attempts.popleft()
            if not attempts:
                del self._attempts[key]
