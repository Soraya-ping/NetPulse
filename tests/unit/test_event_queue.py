"""Unit tests for BoundedEventQueue and MonitorEvent."""

import threading
import time
from datetime import UTC, datetime, timedelta, timezone

import pytest

from netpulse.core.errors import ValidationError
from netpulse.monitor.events import BoundedEventQueue, MonitorEvent, MonitorEventKind

NOW = datetime(2026, 3, 15, 12, 0, 0, tzinfo=UTC)


def make_event(device_id: int = 1, generation: int = 1) -> MonitorEvent:
    return MonitorEvent(
        kind=MonitorEventKind.WORKER_STARTED,
        device_id=device_id,
        timestamp=NOW,
        generation=generation,
    )


def test_event_rejects_naive_timestamp():
    with pytest.raises(ValidationError):
        MonitorEvent(
            kind=MonitorEventKind.WORKER_STARTED,
            device_id=1,
            timestamp=datetime(2026, 3, 15, 12, 0, 0),
            generation=1,
        )


def test_event_normalizes_timestamp_to_utc():
    plus_two = timezone(timedelta(hours=2))
    ev = MonitorEvent(
        kind=MonitorEventKind.WORKER_STARTED,
        device_id=1,
        timestamp=datetime(2026, 3, 15, 14, 0, 0, tzinfo=plus_two),
        generation=1,
    )
    assert ev.timestamp == NOW
    assert ev.timestamp.tzinfo is UTC


@pytest.mark.parametrize("bad_size", [0, -1, True, False, "10", 1.5])
def test_invalid_maxsize_raises(bad_size):
    with pytest.raises(ValidationError):
        BoundedEventQueue(maxsize=bad_size)


def test_fifo_put_and_get_nowait():
    q = BoundedEventQueue(maxsize=3)
    e1, e2 = make_event(1), make_event(2)
    assert q.put(e1) is True
    assert q.put(e2) is True
    assert len(q) == 2
    assert q.dropped_count == 0
    assert q.get_nowait() == e1
    assert q.get_nowait() == e2
    assert q.get_nowait() is None


def test_overflow_drops_oldest_and_counts_drops():
    q = BoundedEventQueue(maxsize=2)
    e1, e2, e3, e4 = make_event(1), make_event(2), make_event(3), make_event(4)
    assert q.put(e1) is True
    assert q.put(e2) is True
    assert q.put(e3) is False
    assert q.put(e4) is False
    assert q.dropped_count == 2
    assert len(q) == 2
    assert q.drain() == [e3, e4]
    assert len(q) == 0


def test_drain_with_max_items_and_clear():
    q = BoundedEventQueue(maxsize=5)
    events = [make_event(i) for i in range(1, 5)]
    for ev in events:
        q.put(ev)
    assert q.drain(max_items=2) == events[:2]
    assert len(q) == 2
    assert q.clear() == 2
    assert len(q) == 0


def test_get_timeout_returns_none_when_empty():
    q = BoundedEventQueue(maxsize=2)
    assert q.get(timeout=0) is None
    assert q.get(timeout=0.02) is None


def test_get_wakes_up_when_producer_puts():
    q = BoundedEventQueue(maxsize=2)
    ev = make_event(42)

    def producer():
        time.sleep(0.03)
        q.put(ev)

    t = threading.Thread(target=producer)
    t.start()
    try:
        received = q.get(timeout=1.0)
        assert received == ev
    finally:
        t.join(timeout=1.0)
