"""Unit tests for DeviceWorker lifecycle, interruptible wait, and error handling."""

import threading
import time
from datetime import UTC, datetime

import pytest

from netpulse.core import ConnectivityResult, Device, DeviceStatus, ValidationError
from netpulse.monitor.worker import DeviceWorker

NOW = datetime(2026, 3, 15, 12, 0, 0, tzinfo=UTC)


def make_online(target: str) -> ConnectivityResult:
    return ConnectivityResult(
        target=target,
        status=DeviceStatus.ONLINE,
        checked_at=NOW,
        resolved_ip="192.168.1.1",
        latency_ms=4.0,
        packet_loss_percent=0.0,
    )


def _noop(*_args):
    return None


def test_worker_validation_errors():
    dummy_checker = type("C", (), {"check": lambda self, target: make_online(target)})()

    with pytest.raises(ValidationError):
        DeviceWorker(
            device=Device(name="NoId", address="192.168.1.1"),
            generation=1,
            checker=dummy_checker,
            on_check_result=_noop,
            on_worker_error=_noop,
            on_worker_started=_noop,
            on_worker_stopped=_noop,
            is_valid=lambda d, g: True,
        )

    with pytest.raises(ValidationError):
        DeviceWorker(
            device=Device(id=1, name="Archived", address="192.168.1.1", archived_at=NOW),
            generation=1,
            checker=dummy_checker,
            on_check_result=_noop,
            on_worker_error=_noop,
            on_worker_started=_noop,
            on_worker_stopped=_noop,
            is_valid=lambda d, g: True,
        )

    with pytest.raises(ValidationError):
        DeviceWorker(
            device=Device(id=1, name="BadGen", address="192.168.1.1"),
            generation=0,
            checker=dummy_checker,
            on_check_result=_noop,
            on_worker_error=_noop,
            on_worker_started=_noop,
            on_worker_stopped=_noop,
            is_valid=lambda d, g: True,
        )


def test_interruptible_wait_stops_quickly_even_with_long_interval():
    checked = threading.Event()
    started = []
    stopped = []
    results = []

    class FakeChecker:
        def check(self, target: str) -> ConnectivityResult:
            checked.set()
            return make_online(target)

    device = Device(id=1, name="SlowInterval", address="192.168.1.1", interval_seconds=3600)
    worker = DeviceWorker(
        device=device,
        generation=1,
        checker=FakeChecker(),
        on_check_result=lambda d, g, r: results.append((d, g, r)),
        on_worker_error=_noop,
        on_worker_started=lambda d, g: started.append((d, g)),
        on_worker_stopped=lambda d, g: stopped.append((d, g)),
        is_valid=lambda d, g: True,
    )
    worker.start()
    try:
        assert checked.wait(timeout=2.0)
        t0 = time.monotonic()
        worker.request_stop()
        assert worker.join(timeout=2.0) is True
        elapsed = time.monotonic() - t0
        assert elapsed < 0.5
    finally:
        worker.request_stop()
        worker.join(timeout=2.0)

    assert started == [(1, 1)]
    assert stopped == [(1, 1)]
    assert len(results) == 1


def test_initial_delay_is_interruptible():
    called = threading.Event()

    class FakeChecker:
        def check(self, target: str) -> ConnectivityResult:
            called.set()
            return make_online(target)

    device = Device(id=2, name="Delayed", address="192.168.1.2", interval_seconds=60)
    worker = DeviceWorker(
        device=device,
        generation=1,
        checker=FakeChecker(),
        on_check_result=_noop,
        on_worker_error=_noop,
        on_worker_started=_noop,
        on_worker_stopped=_noop,
        is_valid=lambda d, g: True,
        initial_delay_seconds=30.0,
    )
    worker.start()
    worker.request_stop()
    assert worker.join(timeout=1.0) is True
    assert not called.is_set()


def test_stale_result_discarded_when_invalidated_mid_check():
    in_check = threading.Event()
    release = threading.Event()
    valid = True
    results = []

    class BlockingChecker:
        def check(self, target: str) -> ConnectivityResult:
            in_check.set()
            release.wait(timeout=2.0)
            return make_online(target)

    device = Device(id=3, name="MidCheck", address="192.168.1.3", interval_seconds=1)
    worker = DeviceWorker(
        device=device,
        generation=1,
        checker=BlockingChecker(),
        on_check_result=lambda d, g, r: results.append(r),
        on_worker_error=_noop,
        on_worker_started=_noop,
        on_worker_stopped=_noop,
        is_valid=lambda d, g: valid,
    )
    worker.start()
    try:
        assert in_check.wait(timeout=2.0)
        valid = False
        release.set()
        assert worker.join(timeout=2.0) is True
    finally:
        release.set()
        worker.request_stop()
        worker.join(timeout=2.0)

    assert results == []


def test_unexpected_checker_error_is_reported_and_logged(caplog):
    errored = threading.Event()
    errors = []

    class ExplodingChecker:
        def check(self, target: str) -> ConnectivityResult:
            raise RuntimeError("boom")

    def on_err(d, g, exc):
        errors.append((d, g, exc))
        errored.set()

    device = Device(id=4, name="Exploder", address="192.168.1.4", interval_seconds=60)
    worker = DeviceWorker(
        device=device,
        generation=1,
        checker=ExplodingChecker(),
        on_check_result=_noop,
        on_worker_error=on_err,
        on_worker_started=_noop,
        on_worker_stopped=_noop,
        is_valid=lambda d, g: True,
    )
    with caplog.at_level("ERROR"):
        worker.start()
        try:
            assert errored.wait(timeout=2.0)
        finally:
            worker.request_stop()
            assert worker.join(timeout=2.0) is True

    assert len(errors) == 1
    assert isinstance(errors[0][2], RuntimeError)
    assert "Unexpected error checking device 4" in caplog.text
