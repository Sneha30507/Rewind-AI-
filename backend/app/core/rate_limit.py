"""Tiny in-memory limiter for failed logins (brute-force protection).

Counts FAILED attempts per key (client address + email) inside a sliding window.
Once the limit is reached the key is blocked until old failures age out. A
successful login clears the key. State lives in this process only, which is fine
for a single local/dev server; use a shared store (e.g. Redis) when you deploy
several workers.
"""

import threading
import time
from collections import defaultdict, deque


class FailedAttemptLimiter:
    def __init__(self, max_failures: int, window_seconds: float, clock=time.monotonic) -> None:
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self._clock = clock
        self._failures: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque[float]:
        attempts = self._failures[key]
        while attempts and now - attempts[0] >= self.window_seconds:
            attempts.popleft()
        if not attempts:
            self._failures.pop(key, None)
        return attempts

    def retry_after(self, key: str) -> int:
        """Seconds until this key may try again; 0 when it is not blocked."""
        with self._lock:
            now = self._clock()
            attempts = self._prune(key, now)
            if len(attempts) < self.max_failures:
                return 0
            return max(1, int(self.window_seconds - (now - attempts[0])) + 1)

    def record_failure(self, key: str) -> None:
        with self._lock:
            now = self._clock()
            self._prune(key, now)
            self._failures[key].append(now)

    def reset(self, key: str | None = None) -> None:
        with self._lock:
            if key is None:
                self._failures.clear()
            else:
                self._failures.pop(key, None)


# Shared by the login route. Limits come from Settings (see app/core/config.py).
login_limiter = FailedAttemptLimiter(max_failures=5, window_seconds=15 * 60)
