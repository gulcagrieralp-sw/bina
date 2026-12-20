"""Basit kayan pencere sınırlayıcı (bellek içi).

Daire kodu tahminini yavaşlatmak için hatalı denemeler sayılır: kullanıcı başına ve IP başına.
Kod alanı ~2^39 olduğundan bu sınırla kaba kuvvet pratikte imkânsızdır.

Sınır: tek sunucu süreci varsayılır (demo ve ilk bulut kurulumu böyle). Birden fazla süreç
çalıştırılırsa sayaç ortak bir yere (ör. Redis ya da veritabanı) taşınmalıdır.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque


class SlidingWindow:
    def __init__(self, limit: int, window_sec: float) -> None:
        self.limit, self.window = limit, window_sec
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _trim(self, q: deque[float], now: float) -> None:
        while q and q[0] <= now - self.window:
            q.popleft()

    def blocked(self, key: str, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        with self._lock:
            q = self._hits.get(key)
            if not q:
                return False
            self._trim(q, now)
            return len(q) >= self.limit

    def hit(self, key: str, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        with self._lock:
            q = self._hits[key]
            self._trim(q, now)
            q.append(now)


class JoinLimiter:
    WINDOW_SEC = 15 * 60

    def __init__(self, per_user: int, per_ip: int) -> None:
        self.user = SlidingWindow(per_user, self.WINDOW_SEC)
        self.ip = SlidingWindow(per_ip, self.WINDOW_SEC)

    def blocked(self, user_id: str, ip: str | None) -> bool:
        return self.user.blocked(user_id) or (ip is not None and self.ip.blocked(ip))

    def failed(self, user_id: str, ip: str | None) -> None:
        self.user.hit(user_id)
        if ip is not None:
            self.ip.hit(ip)
