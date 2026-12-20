"""Unit tests for thread-safe GUI controllers (ConnectivityCheckRunner)."""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime

import pytest

from netpulse.core.connectivity import ConnectivityResult
from netpulse.core.errors import PingExecutionError, ValidationError
from netpulse.core.models import DeviceStatus
from netpulse.gui.controllers import ConnectivityCheckRunner


class _StubChecker:
    def __init__(
        self,
        *,
        result: ConnectivityResult | None = None,
        error: Exception | None = None,
        gate: threading.Event | None = None,
    ) -> None:
        self._result = result
        self._error = error
        self._gate = gate
        self.worker_thread_id: int | None = None

    def check(self, target: str) -> ConnectivityResult:
        self.worker_thread_id = threading.get_ident()
        if self._gate is not None:
            self._gate.wait(timeout=2.0)
        if self._error is not None:
            raise self._error
        assert self._result is not None
        return self._result


def _wait_for_outcomes(runner: ConnectivityCheckRunner, timeout: float = 2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        outcomes = runner.poll_results()
        if outcomes:
            return outcomes
        time.sleep(0.01)
    return []


def test_runner_executes_off_main_thread_and_delivers_outcome():
    main_tid = threading.get_ident()
    expected = ConnectivityResult(
        target="8.8.8.8",
        resolved_ip="8.8.8.8",
        status=DeviceStatus.ONLINE,
        latency_ms=11.5,
        packet_loss_percent=0.0,
        checked_at=datetime.now(UTC),
    )
    stub = _StubChecker(result=expected)
    runner = ConnectivityCheckRunner(lambda: stub)

    req_id = runner.start_check("8.8.8.8")
    outcomes = _wait_for_outcomes(runner)

    assert len(outcomes) == 1
    assert outcomes[0].request_id == req_id
    assert outcomes[0].error is None
    assert outcomes[0].result == expected
    assert stub.worker_thread_id is not None
    assert stub.worker_thread_id != main_tid
    assert runner.is_running is False


def test_runner_rejects_invalid_target_immediately():
    runner = ConnectivityCheckRunner(lambda: _StubChecker())
    with pytest.raises(ValidationError):
        runner.start_check("not a valid target!!")
    assert runner.is_running is False


def test_runner_blocks_concurrent_checks():
    gate = threading.Event()
    expected = ConnectivityResult(
        target="1.1.1.1",
        resolved_ip="1.1.1.1",
        status=DeviceStatus.ONLINE,
        latency_ms=5.0,
        packet_loss_percent=0.0,
        checked_at=datetime.now(UTC),
    )
    runner = ConnectivityCheckRunner(lambda: _StubChecker(result=expected, gate=gate))
    runner.start_check("1.1.1.1")
    try:
        assert runner.is_running is True
        with pytest.raises(ValidationError, match="already in progress"):
            runner.start_check("8.8.8.8")
    finally:
        gate.set()
    outcomes = _wait_for_outcomes(runner)
    assert len(outcomes) == 1
    assert runner.is_running is False


def test_runner_captures_netpulse_error_without_crashing():
    runner = ConnectivityCheckRunner(lambda: _StubChecker(error=PingExecutionError("ping failed")))
    runner.start_check("192.168.1.1")
    outcomes = _wait_for_outcomes(runner)
    assert len(outcomes) == 1
    assert outcomes[0].result is None
    assert outcomes[0].error == "ping failed"
    assert runner.is_running is False
