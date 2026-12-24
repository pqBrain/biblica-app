"""One search at a time, people first (P8.50).

The site and the bots' library (mcp_http.py) share one model and one slow disk, so searches take
turns. `TurnLock` works like `threading.Lock` in a `with` block for people; `lock.bot` is the
same lock for bots. When a search ends, the next waiting person goes before any waiting bot, in
order of arrival. After `ahead` people in a row have passed a waiting bot, one bot goes, so bots
never wait for ever. A running search is never interrupted.
"""
from __future__ import annotations

import collections
import threading


class TurnLock:
    def __init__(self, ahead: int = 4):
        self.ahead = ahead
        self.bot = _Bot(self)
        self._m = threading.Lock()
        self._held = False
        self._passed = 0                      # people served while a bot was waiting
        self._people: collections.deque[threading.Event] = collections.deque()
        self._bots: collections.deque[threading.Event] = collections.deque()

    def _acquire(self, queue: collections.deque, timeout: float | None = None) -> bool:
        with self._m:
            if not self._held:                # free means that nobody waits: a release hands over
                self._held = True
                return True
            turn = threading.Event()
            queue.append(turn)
        if turn.wait(timeout):
            return True
        with self._m:
            if turn.is_set():                 # handed over while the wait ran out
                return True
            queue.remove(turn)
            return False

    def _release(self) -> None:
        with self._m:
            if self._bots and (not self._people or self._passed >= self.ahead):
                self._passed = 0
                self._bots.popleft().set()
            elif self._people:
                self._passed = self._passed + 1 if self._bots else 0
                self._people.popleft().set()
            else:
                self._passed = 0
                self._held = False

    def __enter__(self) -> "TurnLock":
        self._acquire(self._people)
        return self

    def __exit__(self, *_exc) -> None:
        self._release()


class _Bot:
    """The bots' side of a TurnLock."""

    def __init__(self, lock: TurnLock):
        self._lock = lock

    def acquire(self, timeout: float | None = None) -> bool:
        return self._lock._acquire(self._lock._bots, timeout)

    def release(self) -> None:
        self._lock._release()

    def __enter__(self) -> "_Bot":
        self.acquire()
        return self

    def __exit__(self, *_exc) -> None:
        self.release()
