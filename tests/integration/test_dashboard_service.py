"""Integration tests for DashboardService."""

import time
from datetime import UTC, datetime, timedelta

import pytest

from netpulse.application import DashboardService, StatusSource
from netpulse.core import (
    ConnectivityResult,
    Device,
    DeviceStatus,
    MonitoringResult,
    ValidationError,
)
from netpulse.monitor import MonitorManager

BASE_TIME = datetime(2026, 3, 20, 10, 0, 0, tzinfo=UTC)


def test_empty_database_avoids_division_by_zero(device_repo, history_repo):
    with MonitorManager(device_repo, history_repo) as manager:
        svc = DashboardService(device_repo, history_repo, manager, clock=lambda: BASE_TIME)
        stats = svc.get_dashboard_stats()

    assert stats.total_active_devices == 0
    assert stats.enabled_devices == 0
    assert stats.disabled_devices == 0
    assert stats.archived_devices == 0
    assert stats.currently_monitored_devices == 0
    assert stats.online_devices == 0
    assert stats.degraded_devices == 0
    assert stats.offline_devices == 0
    assert stats.unknown_devices == 0
    assert stats.devices_without_history == 0
    assert stats.devices_with_known_status == 0
    assert stats.availability_percent is None
    assert stats.recent_activity == ()
    assert stats.device_overviews == ()


def test_devices_without_known_status_not_counted_as_online_or_offline(device_repo, history_repo):
    d_no_hist = device_repo.add(Device(name="NoHist", address="10.0.0.1"))
    d_unknown = device_repo.add(Device(name="DnsFail", address="10.0.0.2"))
    assert d_no_hist.id and d_unknown.id

    history_repo.add(
        MonitoringResult(
            device_id=d_unknown.id,
            checked_at=BASE_TIME,
            status=DeviceStatus.UNKNOWN,
            error_message="DNS failed",
        )
    )

    with MonitorManager(device_repo, history_repo) as manager:
        svc = DashboardService(device_repo, history_repo, manager, clock=lambda: BASE_TIME)
        stats = svc.get_dashboard_stats()

    assert stats.total_active_devices == 2
    assert stats.online_devices == 0
    assert stats.degraded_devices == 0
    assert stats.offline_devices == 0
    assert stats.unknown_devices == 2
    assert stats.devices_without_history == 1
    assert stats.devices_with_known_status == 0
    assert stats.availability_percent is None


def test_counts_statuses_availability_and_archived_exclusion(device_repo, history_repo):
    d_online = device_repo.add(Device(name="Online", address="10.0.0.1", enabled=True))
    d_degraded = device_repo.add(Device(name="Degraded", address="10.0.0.2", enabled=True))
    d_offline = device_repo.add(Device(name="Offline", address="10.0.0.3", enabled=False))
    d_no_hist = device_repo.add(Device(name="NoHistory", address="10.0.0.4", enabled=True))
    d_archived = device_repo.add(Device(name="Archived", address="10.0.0.5", enabled=True))
    assert d_online.id and d_degraded.id and d_offline.id and d_no_hist.id and d_archived.id

    history_repo.add(
        MonitoringResult(
            device_id=d_online.id,
            checked_at=BASE_TIME + timedelta(seconds=10),
            status=DeviceStatus.ONLINE,
            latency_ms=5.0,
            packet_loss_percent=0.0,
        )
    )
    history_repo.add(
        MonitoringResult(
            device_id=d_degraded.id,
            checked_at=BASE_TIME + timedelta(seconds=20),
            status=DeviceStatus.DEGRADED,
            latency_ms=25.0,
            packet_loss_percent=50.0,
        )
    )
    history_repo.add(
        MonitoringResult(
            device_id=d_offline.id,
            checked_at=BASE_TIME + timedelta(seconds=30),
            status=DeviceStatus.OFFLINE,
            packet_loss_percent=100.0,
            error_message="No reply",
        )
    )
    history_repo.add(
        MonitoringResult(
            device_id=d_archived.id,
            checked_at=BASE_TIME + timedelta(seconds=40),
            status=DeviceStatus.OFFLINE,
            packet_loss_percent=100.0,
            error_message="Old offline",
        )
    )
    device_repo.delete(d_archived.id)

    with MonitorManager(device_repo, history_repo) as manager:
        svc = DashboardService(device_repo, history_repo, manager, clock=lambda: BASE_TIME)
        stats = svc.get_dashboard_stats(recent_limit=2)

    assert stats.total_active_devices == 4
    assert stats.enabled_devices == 3
    assert stats.disabled_devices == 1
    assert stats.archived_devices == 1
    assert stats.currently_monitored_devices == 0
    assert stats.online_devices == 1
    assert stats.degraded_devices == 1
    assert stats.offline_devices == 1
    assert stats.unknown_devices == 1
    assert stats.devices_without_history == 1
    assert stats.devices_with_known_status == 3
    assert stats.availability_percent is not None
    assert abs(stats.availability_percent - (200.0 / 3.0)) < 1e-6

    assert len(stats.recent_activity) == 2
    assert stats.recent_activity[0].device_id == d_offline.id
    assert stats.recent_activity[1].device_id == d_degraded.id

    by_id = {ov.device.id: ov for ov in stats.device_overviews}
    assert by_id[d_online.id].status_source is StatusSource.HISTORY
    assert by_id[d_online.id].live_status is None
    assert by_id[d_online.id].latest_historical_status is DeviceStatus.ONLINE
    assert by_id[d_no_hist.id].status_source is StatusSource.NONE
    assert by_id[d_no_hist.id].live_status is None
    assert by_id[d_no_hist.id].latest_historical_status is None
    assert by_id[d_no_hist.id].has_history is False
    assert d_archived.id not in by_id


def test_live_status_is_distinguished_from_historical_status(device_repo, history_repo):
    dev = device_repo.add(Device(name="LiveNode", address="192.168.1.1", interval_seconds=60))
    assert dev.id is not None

    history_repo.add(
        MonitoringResult(
            device_id=dev.id,
            checked_at=BASE_TIME,
            status=DeviceStatus.OFFLINE,
            packet_loss_percent=100.0,
            error_message="Earlier outage",
        )
    )

    class OnlineChecker:
        def check(self, target: str) -> ConnectivityResult:
            return ConnectivityResult(
                target=target,
                status=DeviceStatus.ONLINE,
                checked_at=datetime.now(UTC),
                resolved_ip="192.168.1.1",
                latency_ms=3.0,
                packet_loss_percent=0.0,
            )

    with MonitorManager(device_repo, history_repo, OnlineChecker()) as manager:
        svc = DashboardService(device_repo, history_repo, manager)

        # Before starting monitoring: historical OFFLINE, no live status.
        before = svc.get_dashboard_stats()
        assert before.device_overviews[0].status_source is StatusSource.HISTORY
        assert before.device_overviews[0].live_status is None
        assert before.device_overviews[0].latest_historical_status is DeviceStatus.OFFLINE

        manager.start_device(dev)
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            s = manager.get_state(dev.id)
            if s is not None and s.total_checks >= 1:
                break
            time.sleep(0.01)

        after = svc.get_dashboard_stats()
        assert after.currently_monitored_devices == 1
        assert after.online_devices == 1
        assert after.availability_percent == 100.0
        assert after.device_overviews[0].status_source is StatusSource.LIVE
        assert after.device_overviews[0].live_status is DeviceStatus.ONLINE
        assert after.device_overviews[0].current_status is DeviceStatus.ONLINE


def test_invalid_recent_limit_raises_validation_error(device_repo, history_repo):
    with MonitorManager(device_repo, history_repo) as manager:
        svc = DashboardService(device_repo, history_repo, manager)
        with pytest.raises(ValidationError):
            svc.get_dashboard_stats(recent_limit=-1)
