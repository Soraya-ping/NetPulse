"""Monitoring events and a thread-safe bounded event queue."""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from netpulse.core.connectivity import ConnectivityResult
from netpulse.core.errors import ValidationError
from netpulse.core.models import DeviceStatus, MonitoringResult

DEFAULT_EVENT_QUEUE_SIZE = 1000


class MonitorEventKind(StrEnum):
    """Types of events emitted by :class:`~netpulse.monitor.manager.MonitorManager`."""

    WORKER_STARTED = "worker_started"
    CHECK_COMPLETED = "check_completed"
    STATUS_CHANGED = "status_changed"
    WORKER_ERROR = "worker_error"
    WORKER_STOPPED = "worker_stopped"


@dataclass(frozen=True, slots=True)
class MonitorEvent:
    """One immutable event emitted by the monitoring engine."""

    kind: MonitorEventKind
    device_id: int
    timestamp: datetime
    generation: int
    result: MonitoringResult | None = None
    connectivity_result: ConnectivityResult | None = None
    previous_status: DeviceStatus | None = None
    current_status: DeviceStatus | None = None
    error_message: str | None = None

    def __post_init__(self) -> None:
        if self.timestamp.tzinfo is None or self.timestamp.utcoffset() is None:
            raise ValidationError("timestamp must be timezone-aware")
        object.__setattr__(self, "timestamp", self.timestamp.astimezone(UTC))


class BoundedEventQueue:
    """Thread-safe bounded FIFO queue with a drop-oldest overflow policy.

    Producers (monitoring worker threads) never block when consumers (such as
    the GUI or CLI) fall behind: if the queue is full, the oldest unread event
    is evicted and ``dropped_count`` is incremented.
    """

    def __init__(self, maxsize: int = DEFAULT_EVENT_QUEUE_SIZE) -> None:
        if isinstance(maxsize, bool) or not isinstance(maxsize, int) or maxsize < 1:
            raise ValidationError(f"maxsize must be an integer >= 1, got {maxsize!r}")
        self._maxsize = maxsize
        self._items: deque[MonitorEvent] = deque()
        self._dropped_count = 0
        self._cond = threading.Condition()

    @property
    def maxsize(self) -> int:
        return self._maxsize

    @property
    def dropped_count(self) -> int:
        with self._cond:
            return self._dropped_count

    def __len__(self) -> int:
        with self._cond:
            return len(self._items)

    def put(self, event: MonitorEvent) -> bool:
        """Append ``event`` without blocking.

        Returns ``True`` if appended without eviction, or ``False`` if the
        oldest queued event had to be dropped to make room.
        """
        dropped = False
        with self._cond:
            if len(self._items) >= self._maxsize:
                self._items.popleft()
                self._dropped_count += 1
                dropped = True
            self._items.append(event)
            self._cond.notify()
        return not dropped

    def get(self, *, timeout: float | None = None) -> MonitorEvent | None:
        """Pop and return the oldest event, waiting up to ``timeout`` seconds.

        Returns ``None`` if the timeout expires while the queue is empty.
        ``timeout=None`` waits indefinitely until an event arrives.
        """
        if timeout is not None and (
            isinstance(timeout, bool) or not isinstance(timeout, int | float) or timeout < 0
        ):
            raise ValidationError(f"timeout must be a number >= 0 or None, got {timeout!r}")

        with self._cond:
            if not self._items:
                if timeout == 0:
                    return None
                if timeout is None:
                    while not self._items:
                        self._cond.wait()
                else:
                    deadline = time.monotonic() + float(timeout)
                    while not self._items:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            return None
                        self._cond.wait(timeout=remaining)
            return self._items.popleft()

    def get_nowait(self) -> MonitorEvent | None:
        """Pop and return the oldest event immediately, or ``None`` if empty."""
        with self._cond:
            return self._items.popleft() if self._items else None

    def drain(self, max_items: int | None = None) -> list[MonitorEvent]:
        """Atomically pop up to ``max_items`` (or all) queued events in FIFO order."""
        if max_items is not None and (
            isinstance(max_items, bool) or not isinstance(max_items, int) or max_items < 1
        ):
            raise ValidationError(f"max_items must be an integer >= 1 or None, got {max_items!r}")
        with self._cond:
            if max_items is None or max_items >= len(self._items):
                items = list(self._items)
                self._items.clear()
                return items
            return [self._items.popleft() for _ in range(max_items)]

    def clear(self) -> int:
        """Discard all queued events and return how many were removed."""
        with self._cond:
            count = len(self._items)
            self._items.clear()
            return count
