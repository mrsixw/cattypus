"""The gate every request from one client passes through.

It is what makes threads sharing a client pause, stop and cancel together.
"""

from collections import defaultdict
from collections.abc import Callable, Hashable
from threading import TIMEOUT_MAX, Condition
from time import monotonic

from .errors import CattypusError

__all__ = ["RequestGate"]


class RequestGate:
    """Holds requests back while paused, and refuses them once stopped.

    Requests pass through in lanes. A pause holds up one lane, and a stop
    closes them all.
    """

    def __init__(self) -> None:
        # Guards everything below, and wakes waiting threads on a stop.
        self._changed = Condition()
        self._paused_until: defaultdict[Hashable, float] = defaultdict(float)
        self._make_error: Callable[[], CattypusError] | None = None

    def wait_until_open(self, lane: Hashable) -> None:
        """Return once no pause is running in *lane*.

        Raises:
            CattypusError: If the gate has been stopped, even while waiting.
        """
        with self._changed:
            # Read again after each wait: another thread may have extended it.
            self._wait_until(lambda: self._paused_until[lane])

    def back_off(self, seconds: float) -> None:
        """Hold up this thread alone for *seconds*.

        Raises:
            CattypusError: If the gate has been stopped, even while waiting.
        """
        with self._changed:
            until = monotonic() + seconds
            self._wait_until(lambda: until)

    def pause(self, lane: Hashable, seconds: float) -> bool:
        """Hold up *lane* for *seconds*, extending any pause already running.

        Returns:
            Whether this began a pause, so that threads hitting one limit
            together report it once.
        """
        with self._changed:
            now = monotonic()
            until = self._paused_until[lane]
            self._paused_until[lane] = max(until, now + seconds)
            return until <= now

    def stop(self, make_error: Callable[[], CattypusError]) -> None:
        """Refuse every request from now on, waking any that are waiting.

        Only the first stop counts, so that every thread reports the same
        cause. Each gets its own exception from *make_error*, because raising
        one object in several threads would mix up their tracebacks.
        """
        with self._changed:
            if self._make_error is None:
                self._make_error = make_error
            self._changed.notify_all()

    def _wait_until(self, deadline: Callable[[], float]) -> None:
        """Wait for *deadline*, or raise if stopped. Needs the lock held."""
        while True:
            if self._make_error is not None:
                raise self._make_error()
            remaining = deadline() - monotonic()
            if remaining <= 0:
                return
            self._changed.wait(min(remaining, TIMEOUT_MAX))
