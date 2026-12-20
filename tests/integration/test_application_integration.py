"""Integration tests for NetPulseApplication composition and lifecycle."""

import time
from datetime import UTC, datetime

import pytest

from netpulse.application import (
    ApplicationLifecycleError,
    NetPulseApplication,
    ThemeMode,
)
from netpulse.core import ConnectivityResult, DeviceStatus


def _fake_checker():
    def check(self, target: str) -> ConnectivityResult:
        return ConnectivityResult(
            target=target,
            status=DeviceStatus.ONLINE,
            checked_at=datetime.now(UTC),
            resolved_ip="192.168.1.1",
            latency_ms=6.5,
            packet_loss_percent=0.0,
        )

    return type("FakeChecker", (), {"check": check})()


def test_application_wires_shared_dependencies_and_shuts_down_cleanly(tmp_path):
    app = NetPulseApplication(
        data_dir=tmp_path,
        checker=_fake_checker(),
    )
    try:
        assert app.devices._device_repo is app.monitoring._device_repo
        assert app.devices._monitor_manager is app.monitoring._manager
        assert app.dashboard._monitor_manager is app.monitoring._manager
        assert app.history._history_repo is app.dashboard._history_repo

        dev = app.devices.add_device(
            name="Primary Gateway",
            address="192.168.1.1",
            interval_seconds=1,
        )
        assert dev.id is not None

        started = app.start_monitoring()
        assert started == [dev.id]
        assert app.monitoring.is_monitoring(dev.id)

        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            if app.history.get_latest_result(dev.id) is not None:
                break
            time.sleep(0.01)

        stats = app.dashboard.get_dashboard_stats()
        assert stats.total_active_devices == 1
        assert stats.currently_monitored_devices == 1
        assert stats.online_devices == 1
        assert stats.availability_percent == 100.0

        updated_settings = app.settings.update(theme=ThemeMode.DARK, ping_attempts=2)
        assert updated_settings.theme is ThemeMode.DARK
        assert (tmp_path / "settings.json").is_file()
    finally:
        assert app.shutdown() is True

    assert app.is_closed is True
    assert app.shutdown() is True
    assert app._monitor_manager.active_device_ids() == []

    with pytest.raises(ApplicationLifecycleError):
        _ = app.devices
    with pytest.raises(ApplicationLifecycleError):
        _ = app.monitoring
    with pytest.raises(ApplicationLifecycleError):
        app.start_monitoring()


def test_application_context_manager_stops_workers_on_exit(tmp_path):
    with NetPulseApplication(data_dir=tmp_path, checker=_fake_checker()) as app:
        dev = app.devices.add_device(name="Node1", address="10.0.0.1", interval_seconds=60)
        assert dev.id is not None
        app.monitoring.start_device(dev.id)
        assert app.monitoring.is_monitoring(dev.id)
        manager_ref = app._monitor_manager

    assert app.is_closed is True
    assert manager_ref.active_device_ids() == []


def test_application_recovers_from_corrupted_settings_without_overwriting(tmp_path):
    settings_file = tmp_path / "settings.json"
    settings_file.write_text("{corrupt", encoding="utf-8")
    with NetPulseApplication(data_dir=tmp_path, checker=_fake_checker()) as app:
        assert app.settings.get().ping_attempts == 4
    # Corrupted file on disk must not be silently overwritten.
    assert settings_file.read_text(encoding="utf-8") == "{corrupt"
