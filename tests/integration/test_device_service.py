"""Integration tests for DeviceService."""

import time
from datetime import UTC, datetime

import pytest

from netpulse.application import DeviceService
from netpulse.core import (
    ConnectivityResult,
    DeviceNotFoundError,
    DeviceStatus,
    DuplicateDeviceError,
    MonitoringResult,
    ValidationError,
)
from netpulse.monitor import MonitorManager


def _fake_checker():
    def check(self, target: str) -> ConnectivityResult:
        return ConnectivityResult(
            target=target,
            status=DeviceStatus.ONLINE,
            checked_at=datetime.now(UTC),
            resolved_ip="192.168.1.1",
            latency_ms=5.0,
            packet_loss_percent=0.0,
        )

    return type("FakeChecker", (), {"check": check})()


def test_add_get_list_and_update_device(device_repo):
    svc = DeviceService(device_repo)
    added = svc.add_device(name="Core Router", address="192.168.1.1", interval_seconds=15)
    assert added.id is not None
    assert added.name == "Core Router"
    assert added.address == "192.168.1.1"
    assert added.interval_seconds == 15
    assert added.enabled is True

    fetched = svc.get_device(added.id)
    assert fetched == added
    assert svc.list_devices() == [added]

    updated = svc.update_device(
        added.id,
        name="Edge Router",
        address="10.0.0.1",
        interval_seconds=60,
    )
    assert updated.name == "Edge Router"
    assert updated.address == "10.0.0.1"
    assert updated.interval_seconds == 60


def test_add_rejects_invalid_inputs_and_duplicate_name(device_repo):
    svc = DeviceService(device_repo)
    svc.add_device(name="Router", address="192.168.1.1")

    with pytest.raises(DuplicateDeviceError):
        svc.add_device(name="router", address="192.168.1.2")
    with pytest.raises(ValidationError):
        svc.add_device(name="", address="192.168.1.2")
    with pytest.raises(ValidationError):
        svc.add_device(name="BadAddr", address="not a valid target!!")
    with pytest.raises(ValidationError):
        svc.add_device(name="LeadingDash", address="-t")
    with pytest.raises(ValidationError):
        svc.add_device(name="BadInterval", address="192.168.1.3", interval_seconds=0)


def test_enable_disable_and_monitor_coordination(device_repo, history_repo):
    with MonitorManager(device_repo, history_repo, _fake_checker()) as manager:
        svc = DeviceService(device_repo, manager)
        dev = svc.add_device(name="Switch", address="192.168.1.10", interval_seconds=60)
        assert dev.id is not None

        manager.start_device(dev)
        assert manager.is_monitoring(dev.id)

        gen_before = manager.get_state(dev.id).generation
        svc.update_device(dev.id, address="192.168.1.20")
        assert manager.is_monitoring(dev.id)
        assert manager.get_state(dev.id).generation > gen_before
        assert manager.get_state(dev.id).address == "192.168.1.20"

        disabled = svc.disable_device(dev.id)
        assert disabled.enabled is False
        assert not manager.is_monitoring(dev.id)

        enabled = svc.enable_device(dev.id)
        assert enabled.enabled is True


def test_archive_device_stops_worker_and_preserves_history(device_repo, history_repo):
    with MonitorManager(device_repo, history_repo, _fake_checker()) as manager:
        svc = DeviceService(device_repo, manager)
        dev = svc.add_device(name="Server", address="192.168.1.50", interval_seconds=1)
        assert dev.id is not None

        history_repo.add(
            MonitoringResult(
                device_id=dev.id,
                checked_at=datetime.now(UTC),
                status=DeviceStatus.ONLINE,
                latency_ms=12.0,
                packet_loss_percent=0.0,
            )
        )
        manager.start_device(dev)
        time.sleep(0.05)

        assert svc.archive_device(dev.id) is True
        assert not manager.is_monitoring(dev.id)

    assert svc.list_devices() == []
    archived_list = svc.list_archived_devices()
    assert len(archived_list) == 1
    assert archived_list[0].id == dev.id
    assert archived_list[0].is_archived is True

    with pytest.raises(DeviceNotFoundError):
        svc.get_device(dev.id)
    assert svc.get_device(dev.id, include_archived=True).is_archived is True

    history = history_repo.get_history(dev.id)
    assert len(history) >= 1
