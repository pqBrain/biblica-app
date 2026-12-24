# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8"]
# ///
"""Tests for tools/webapp/turns.py: people before bots, bots still served, one at a time."""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import chat as C  # noqa: E402
from turns import TurnLock  # noqa: E402


def waiting(lock, n):
    end = time.time() + 5
    while len(lock._people) + len(lock._bots) < n:
        assert time.time() < end, "the search did not queue"
        time.sleep(0.001)


def queue(lock, kinds):
    """Hold the lock, queue one search per letter (p person, b bot) in order, let go: the order served."""
    served, threads = [], []

    def search(name, side):
        with side:
            served.append(name)
    with lock:
        for i, kind in enumerate(kinds):
            t = threading.Thread(target=search, args=(f"{kind}{i}", lock if kind == "p" else lock.bot))
            t.start()
            threads.append(t)
            waiting(lock, i + 1)
    for t in threads:
        t.join(5)
        assert not t.is_alive()
    return served


def test_a_waiting_person_goes_before_waiting_bots():
    assert queue(TurnLock(), "bbbp") == ["p3", "b0", "b1", "b2"]


def test_each_side_keeps_its_order():
    assert queue(TurnLock(), "bpbp") == ["p1", "p3", "b0", "b2"]


def test_bots_get_their_turn_under_steady_site_use():
    assert queue(TurnLock(ahead=2), "bbppppp") == ["p2", "p3", "b0", "p4", "p5", "b1", "p6"]


def test_people_who_never_stop_do_not_starve_a_bot():
    """Two people search again and again, so one of them always waits: the bot is served anyway."""
    lock, stop, served = TurnLock(), threading.Event(), threading.Event()

    def person():
        while not stop.is_set():
            with lock:
                time.sleep(0.002)

    def bot():
        with lock.bot:
            served.set()
    people = [threading.Thread(target=person) for _ in range(2)]
    for t in people:
        t.start()
    b = threading.Thread(target=bot)
    b.start()
    ok = served.wait(5)
    stop.set()
    for t in [*people, b]:
        t.join(5)
    assert ok


def test_one_at_a_time_and_free_after_an_error():
    lock, now, most = TurnLock(), [], []

    def search(side):
        with side:
            now.append(1)
            most.append(len(now))
            time.sleep(0.001)
            now.pop()
    threads = [threading.Thread(target=search, args=(s,)) for s in [lock, lock.bot] * 20]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert len(most) == 40 and max(most) == 1
    for side in (lock, lock.bot):
        with pytest.raises(ValueError), side:
            raise ValueError
    with lock:
        pass
    assert not lock._held


def test_the_server_gives_the_bots_the_bot_side():
    src = (Path(__file__).resolve().parent / "server.py").read_text(encoding="utf-8")
    assert "SEARCH_LOCK = TurnLock()" in src
    assert "run_tool = CHAT.make_tool_runner(M, SEARCH_LOCK.bot, app.ready," in src


def test_a_bot_that_waits_too_long_gives_up_and_leaves_the_queue():
    lock = TurnLock()
    with lock:
        assert lock.bot.acquire(0.05) is False
        assert not lock._bots                      # nothing left to hand the lock to
    assert lock.bot.acquire(0.05) is True          # free again after the person's turn
    lock.bot.release()
    assert not lock._held


def test_bot_tool_runner_answers_instead_of_hanging():
    class M:
        @staticmethod
        def tool_search():
            return {"hits": []}

    ready, lock = threading.Event(), TurnLock()
    run = C.make_tool_runner(M, lock.bot, ready, wait_s=0.05, busy_s=0.05)
    assert run("tool_search", [], {})["error"] == C.STARTING
    ready.set()
    with lock:
        assert run("tool_search", [], {})["error"] == C.BUSY
    assert run("tool_search", [], {}) == {"hits": []} and not lock._held
