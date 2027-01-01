"""A clock the tests control, so that no test really waits."""

import threading

import pytest

# A test that waits this long for another thread has gone wrong.
_STUCK_SECONDS = 10


class FakeClock:
    """Stands in for the standard library's clock and timed waits.

    By default a wait passes instantly and moves the clock on. After
    ``hold()``, waits last until ``advance()`` or until something wakes them,
    for tests about threads.
    """

    def __init__(self):
        self.now = 1000.0
        self.waits = []
        self._held = False
        self._conditions = []
        self._sleeping = threading.Semaphore(0)

    def monotonic(self):
        return self.now

    def condition(self):
        clock = self

        class FakeCondition(threading.Condition):
            def wait(self, timeout=None):
                clock.waits.append(timeout)
                if not clock._held:
                    clock.now += timeout
                    return False
                clock._sleeping.release()
                woken = super().wait(_STUCK_SECONDS)
                assert woken, "nothing woke this thread"
                return woken

        condition = FakeCondition()
        self._conditions.append(condition)
        return condition

    def hold(self):
        self._held = True

    def until_sleeping(self, threads):
        """Return once *threads* more waits have begun."""
        for _ in range(threads):
            assert self._sleeping.acquire(timeout=_STUCK_SECONDS)

    def advance(self, seconds):
        self.now += seconds
        for condition in self._conditions:
            with condition:
                condition.notify_all()


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    fake = FakeClock()
    monkeypatch.setattr("cattypus.gate.monotonic", fake.monotonic)
    monkeypatch.setattr("cattypus.gate.Condition", fake.condition)
    return fake
