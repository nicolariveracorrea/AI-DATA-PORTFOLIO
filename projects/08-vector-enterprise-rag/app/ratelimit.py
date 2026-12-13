"""Limitador de tasa en memoria (ventana deslizante).

Suficiente para una instancia única; en un despliegue con varias réplicas debe
sustituirse por un limitador compartido (por ejemplo, en el API gateway/Redis).
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque


class SlidingWindowRateLimiter:
    def __init__(self, limit: int, window_seconds: float = 60.0) -> None:
        if limit < 0:
            raise ValueError("limit no puede ser negativo")
        if window_seconds <= 0:
            raise ValueError("window_seconds debe ser positivo")
        self.limit = limit
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        """True si la petición se permite; False si supera el límite."""
        if self.limit == 0:
            return True
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            hits = self._hits[key]
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if len(hits) >= self.limit:
                return False
            hits.append(now)
            return True

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()
