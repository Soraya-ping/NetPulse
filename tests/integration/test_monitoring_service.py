"""Integration tests for MonitoringService."""

import time
from datetime import UTC, datetime

import pytest

from netpulse.application import MonitoringLifecycleError, MonitoringService
from netpulse.core import (
    ConnectivityResult,
    Device,
    DeviceNotFoundError,
    DeviceStatus,
    ValidationError,
)
from netpulse.monitor import MonitorEventKind, MonitorManager


def _fake_checker():
    def check(self, target: str) -> ConnectivityResult:
        return ConnectivityResult(
            target=target,
            status=DeviceStatus.ONLINE,
            checked_at=datetime.now(UTC),
            resolved_ip="192.168.1.1",
            latency_ms=4.0,
            packet_loss_percent=0.0,
        )

    return type("FakeChecker", (), {"check": check})()


def test_start_stop_restart_and_events(device_repo, history_repo):
    d1 = device_repo.add(Device(name="Gateway", address="192.168.1.1", interval_seconds=60))
    assert d1.id is not None

    with MonitorManager(device_repo, history_repo, _fake_checker()) as manager:
        svc = MonitoringService(manager, device_repo)
        assert svc.start_device(d1.id) is True
        assert svc.start_device(d1.id) is False
        assert svc.is_monitoring(d1.id) is True
        assert svc.active_device_ids() == [d1.id]

        time.sleep(0.1)
        state = svc.get_state(d1.id)
        assert state is not None
        assert state.generation == 1

        assert svc.restart_device(d1.id) is True
        restarted_state = svc.get_state(d1.id)
        assert restarted_state is not None
        assert restarted_state.generation > 1

        assert svc.stop_device(d1.id) is True
        assert svc.is_monitoring(d1.id) is False

        events = svc.drain_events()
        kinds = [e.kind for e in events]
        assert MonitorEventKind.WORKER_STARTED in kinds
        assert MonitorEventKind.WORKER_STOPPED in kinds


def test_start_all_stop_all_and_sync_devices(device_repo, history_repo):
    d1 = device_repo.add(Device(name="A", address="10.0.0.1", interval_seconds=60))
    d2 = device_repo.add(Device(name="B", address="10.0.0.2", interval_seconds=60))
    d3 = device_repo.add(Device(name="Disabled", address="10.0.0.3", enabled=False))
    assert d1.id and d2.id and d3.id

    with MonitorManager(device_repo, history_repo, _fake_checker()) as manager:
        svc = MonitoringService(manager, device_repo)
        started = svc.start_all()
        assert sorted(started) == sorted([d1.id, d2.id])
        assert len(svc.get_all_states()) == 2

        device_repo.update(Device(id=d2.id, name=d2.name, address=d2.address, enabled=False))
        diff = svc.sync_devices()
        assert diff["stopped"] == [d2.id]
        assert svc.active_device_ids() == [d1.id]

        assert svc.stop_all() is True
        assert svc.active_device_ids() == []


def test_unknown_and_disabled_device_errors(device_repo, history_repo):
    disabled = device_repo.add(Device(name="Off", address="10.0.0.9", enabled=False))
    assert disabled.id is not None

    with MonitorManager(device_repo, history_repo, _fake_checker()) as manager:
        svc = MonitoringService(manager, device_repo)

        with pytest.raises(DeviceNotFoundError):
            svc.start_device(9999)
        with pytest.raises(DeviceNotFoundError):
            svc.restart_device(9999)
        with pytest.raises(MonitoringLifecycleError):
            svc.start_device(disabled.id)
        with pytest.raises(MonitoringLifecycleError):
            svc.restart_device(disabled.id)
        with pytest.raises(ValidationError):
            svc.start_device(-1)
