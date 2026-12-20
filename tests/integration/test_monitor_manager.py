"""Integration tests for MonitorManager with a real temporary SQLite database."""

import threading
import time
from datetime import UTC, datetime

import pytest

from netpulse.core import (
    ConnectivityResult,
    Device,
    DeviceNotFoundError,
    DeviceStatus,
    FailureKind,
    StorageError,
    ValidationError,
)
from netpulse.monitor import MonitorEventKind, MonitorManager, WorkerState


def make_result(
    target: str,
    *,
    status: DeviceStatus = DeviceStatus.ONLINE,
    latency_ms: float | None = 10.0,
) -> ConnectivityResult:
    now = datetime.now(UTC)
    if status is DeviceStatus.ONLINE:
        return ConnectivityResult(
            target=target,
            status=DeviceStatus.ONLINE,
            checked_at=now,
            resolved_ip="192.168.1.1",
            latency_ms=latency_ms,
            packet_loss_percent=0.0,
        )
    if status is DeviceStatus.OFFLINE:
        return ConnectivityResult(
            target=target,
            status=DeviceStatus.OFFLINE,
            checked_at=now,
            resolved_ip="192.168.1.1",
            packet_loss_percent=100.0,
            failure_kind=FailureKind.NO_REPLY,
            error_message="No reply",
        )
    return ConnectivityResult(
        target=target,
        status=DeviceStatus.UNKNOWN,
        checked_at=now,
        failure_kind=FailureKind.DNS_FAILURE,
        error_message="DNS failed",
    )


def wait_until(predicate, *, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def test_start_persists_results_updates_state_and_emits_status_change(device_repo, history_repo):
    device = device_repo.add(Device(name="Gateway", address="192.168.1.1", interval_seconds=1))
    assert device.id is not None

    outcomes = [DeviceStatus.ONLINE, DeviceStatus.OFFLINE]
    call_idx = 0
    lock = threading.Lock()

    class SwitchingChecker:
        def check(self, target: str) -> ConnectivityResult:
            nonlocal call_idx
            with lock:
                status = outcomes[min(call_idx, len(outcomes) - 1)]
                call_idx += 1
            return make_result(target, status=status)

    with MonitorManager(device_repo, history_repo, SwitchingChecker()) as manager:
        assert manager.start_device(device) is True
        assert wait_until(lambda: len(history_repo.get_history(device.id)) >= 2, timeout=4.0)
        state = manager.get_state(device.id)
        assert state is not None
        assert state.total_checks >= 2
        assert state.last_status is DeviceStatus.OFFLINE
        assert state.consecutive_failures >= 1

    events = manager.event_queue.drain()
    kinds = [e.kind for e in events]
    assert MonitorEventKind.WORKER_STARTED in kinds
    assert MonitorEventKind.CHECK_COMPLETED in kinds
    assert MonitorEventKind.STATUS_CHANGED in kinds
    assert MonitorEventKind.WORKER_STOPPED in kinds

    status_events = [e for e in events if e.kind is MonitorEventKind.STATUS_CHANGED]
    assert status_events[0].previous_status is DeviceStatus.ONLINE
    assert status_events[0].current_status is DeviceStatus.OFFLINE


def test_duplicate_monitoring_is_prevented(device_repo, history_repo):
    device = device_repo.add(Device(name="Router", address="192.168.1.1", interval_seconds=60))
    assert device.id is not None
    checker = type("C", (), {"check": lambda self, t: make_result(t)})()

    with MonitorManager(device_repo, history_repo, checker) as manager:
        assert manager.start_device(device) is True
        assert manager.start_device(device) is False
        assert manager.start_device(device.id) is False
        assert manager.start_all() == []
        assert manager.active_device_ids() == [device.id]


def test_start_rejects_unsaved_disabled_and_archived_devices(device_repo, history_repo):
    checker = type("C", (), {"check": lambda self, t: make_result(t)})()
    disabled = device_repo.add(Device(name="Disabled", address="192.168.1.2", enabled=False))
    archived = device_repo.add(Device(name="Archived", address="192.168.1.3"))
    assert archived.id is not None
    device_repo.delete(archived.id)
    archived_row = device_repo.get(archived.id, include_archived=True)

    with MonitorManager(device_repo, history_repo, checker) as manager:
        with pytest.raises(ValidationError):
            manager.start_device(Device(name="Unsaved", address="192.168.1.9"))
        with pytest.raises(ValidationError):
            manager.start_device(disabled)
        with pytest.raises(ValidationError):
            manager.start_device(archived_row)
        with pytest.raises(DeviceNotFoundError):
            manager.start_device(archived.id)


def test_archive_mid_check_does_not_deadlock_discards_stale_and_preserves_history(
    device_repo, history_repo
):
    device = device_repo.add(Device(name="Switch", address="192.168.1.10", interval_seconds=1))
    assert device.id is not None

    second_started = threading.Event()
    release_second = threading.Event()
    calls = 0

    class GateChecker:
        def check(self, target: str) -> ConnectivityResult:
            nonlocal calls
            calls += 1
            if calls == 1:
                return make_result(target, status=DeviceStatus.ONLINE, latency_ms=5.0)
            second_started.set()
            release_second.wait(timeout=3.0)
            return make_result(target, status=DeviceStatus.OFFLINE)

    with MonitorManager(device_repo, history_repo, GateChecker()) as manager:
        assert manager.start_device(device) is True
        assert wait_until(lambda: len(history_repo.get_history(device.id)) == 1, timeout=3.0)

        assert second_started.wait(timeout=3.0)

        def releaser():
            time.sleep(0.05)
            release_second.set()

        t = threading.Thread(target=releaser)
        t.start()
        try:
            joined = manager.archive_device(device.id, join_timeout=3.0)
        finally:
            release_second.set()
            t.join(timeout=2.0)

        assert joined is True
        assert not manager.is_monitoring(device.id)

    history = history_repo.get_history(device.id)
    assert len(history) == 1
    assert history[0].status is DeviceStatus.ONLINE
    assert history[0].latency_ms == 5.0

    archived_device = device_repo.get(device.id, include_archived=True)
    assert archived_device.is_archived is True


def test_external_archival_prevents_persistence_and_stops_worker(device_repo, history_repo):
    device = device_repo.add(Device(name="ExternalArchive", address="192.168.1.11"))
    assert device.id is not None

    in_check = threading.Event()
    release = threading.Event()

    class BlockingChecker:
        def check(self, target: str) -> ConnectivityResult:
            in_check.set()
            release.wait(timeout=3.0)
            return make_result(target, status=DeviceStatus.ONLINE)

    with MonitorManager(device_repo, history_repo, BlockingChecker()) as manager:
        manager.start_device(device)
        assert in_check.wait(timeout=2.0)

        device_repo.delete(device.id)
        release.set()

        assert wait_until(lambda: not manager.is_monitoring(device.id), timeout=2.0)

    assert history_repo.get_history(device.id) == []


def test_restart_discards_stale_result_from_previous_generation(device_repo, history_repo):
    device = device_repo.add(Device(name="Editable", address="10.0.0.1", interval_seconds=60))
    assert device.id is not None

    old_in_flight = threading.Event()
    release_old = threading.Event()
    new_done = threading.Event()

    class AddressAwareChecker:
        def check(self, target: str) -> ConnectivityResult:
            if target == "10.0.0.1":
                old_in_flight.set()
                release_old.wait(timeout=3.0)
                return make_result(target, status=DeviceStatus.OFFLINE)
            res = make_result(target, status=DeviceStatus.ONLINE, latency_ms=3.0)
            new_done.set()
            return res

    with MonitorManager(device_repo, history_repo, AddressAwareChecker()) as manager:
        manager.start_device(device)
        assert old_in_flight.wait(timeout=2.0)

        updated = device_repo.update(
            Device(
                id=device.id,
                name=device.name,
                address="10.0.0.2",
                interval_seconds=60,
                enabled=True,
            )
        )
        manager.restart_device(updated, join_timeout=0.05)
        assert new_done.wait(timeout=2.0)
        assert wait_until(lambda: len(history_repo.get_history(device.id)) == 1, timeout=2.0)

        release_old.set()
        time.sleep(0.1)

        history = history_repo.get_history(device.id)
        assert len(history) == 1
        assert history[0].status is DeviceStatus.ONLINE
        state = manager.get_state(device.id)
        assert state is not None
        assert state.address == "10.0.0.2"
        assert state.last_status is DeviceStatus.ONLINE


def test_concurrent_workers_persist_to_sqlite_without_errors(device_repo, history_repo):
    devices = [
        device_repo.add(Device(name=f"Node-{i}", address=f"10.0.0.{i}", interval_seconds=1))
        for i in range(1, 11)
    ]
    checker = type("C", (), {"check": lambda self, t: make_result(t, latency_ms=2.0)})()

    with MonitorManager(device_repo, history_repo, checker) as manager:
        started = manager.start_all(stagger_seconds=0.01)
        assert len(started) == 10
        assert wait_until(
            lambda: all(
                len(history_repo.get_history(d.id)) >= 1 for d in devices if d.id is not None
            ),
            timeout=5.0,
        )
        assert manager.stop_all(join_timeout=3.0) is True

    error_events = [
        e for e in manager.event_queue.drain() if e.kind is MonitorEventKind.WORKER_ERROR
    ]
    assert error_events == []
    for d in devices:
        assert d.id is not None
        assert len(history_repo.get_history(d.id)) >= 1


def test_sync_devices_starts_stops_and_restarts_as_needed(device_repo, history_repo):
    d1 = device_repo.add(Device(name="Keep", address="10.0.0.1", interval_seconds=60))
    d2 = device_repo.add(Device(name="DisableMe", address="10.0.0.2", interval_seconds=60))
    d3 = device_repo.add(Device(name="EditMe", address="10.0.0.3", interval_seconds=60))
    assert d1.id and d2.id and d3.id

    checker = type("C", (), {"check": lambda self, t: make_result(t)})()
    with MonitorManager(device_repo, history_repo, checker) as manager:
        first = manager.sync_devices()
        assert sorted(first["started"]) == sorted([d1.id, d2.id, d3.id])
        assert first["stopped"] == []
        assert first["restarted"] == []

        device_repo.update(Device(id=d2.id, name=d2.name, address=d2.address, enabled=False))
        device_repo.update(Device(id=d3.id, name=d3.name, address="10.0.0.33", interval_seconds=60))
        d4 = device_repo.add(Device(name="NewOne", address="10.0.0.4", interval_seconds=60))
        assert d4.id is not None

        diff = manager.sync_devices()
        assert diff["stopped"] == [d2.id]
        assert diff["restarted"] == [d3.id]
        assert diff["started"] == [d4.id]
        assert manager.active_device_ids() == sorted([d1.id, d3.id, d4.id])


def test_storage_error_during_save_is_logged_and_emitted(device_repo, history_repo, caplog):
    device = device_repo.add(Device(name="FlakyDB", address="192.168.1.50", interval_seconds=60))
    assert device.id is not None

    class FailingHistoryRepo:
        def add(self, result):
            raise StorageError("disk full")

    checker = type("C", (), {"check": lambda self, t: make_result(t)})()

    with caplog.at_level("ERROR"):
        with MonitorManager(device_repo, FailingHistoryRepo(), checker) as manager:
            manager.start_device(device)
            assert wait_until(
                lambda: (
                    (s := manager.get_state(device.id)) is not None
                    and s.worker_state is WorkerState.ERROR
                ),
                timeout=2.0,
            )

    assert "Database error persisting result" in caplog.text
    events = manager.event_queue.drain()
    err_events = [e for e in events if e.kind is MonitorEventKind.WORKER_ERROR]
    assert len(err_events) >= 1
    assert "StorageError: disk full" in (err_events[0].error_message or "")
