"""Integration tests for HistoryService."""

from datetime import UTC, datetime, timedelta

import pytest

from netpulse.application import HistoryService
from netpulse.core import Device, DeviceStatus, MonitoringResult, ValidationError

T0 = datetime(2026, 3, 20, 12, 0, 0, tzinfo=UTC)


def test_history_filtering_limit_latest_and_empty(device_repo, history_repo):
    svc = HistoryService(history_repo, device_repo)
    dev = device_repo.add(Device(name="Router", address="192.168.1.1"))
    assert dev.id is not None

    assert svc.get_device_history(dev.id) == []
    assert svc.get_latest_result(dev.id) is None

    for i in range(4):
        history_repo.add(
            MonitoringResult(
                device_id=dev.id,
                checked_at=T0 + timedelta(minutes=i),
                status=DeviceStatus.ONLINE,
                latency_ms=float(i + 1),
                packet_loss_percent=0.0,
            )
        )

    latest = svc.get_latest_result(dev.id)
    assert latest is not None
    assert latest.latency_ms == 4.0

    limited = svc.get_device_history(dev.id, limit=2)
    assert [r.latency_ms for r in limited] == [4.0, 3.0]

    windowed = svc.get_device_history(
        dev.id,
        since=T0 + timedelta(minutes=1),
        until=T0 + timedelta(minutes=3),
        newest_first=False,
    )
    assert [r.latency_ms for r in windowed] == [2.0, 3.0]

    view = svc.get_device_history_view(dev.id, limit=2)
    assert view.device.id == dev.id
    assert view.count == 2
    assert view.latest is not None
    assert view.latest.latency_ms == 4.0


def test_history_preserves_archived_device_records_and_aggregates_all(device_repo, history_repo):
    svc = HistoryService(history_repo, device_repo)
    d1 = device_repo.add(Device(name="Active", address="10.0.0.1"))
    d2 = device_repo.add(Device(name="Old", address="10.0.0.2"))
    assert d1.id and d2.id

    history_repo.add(
        MonitoringResult(
            device_id=d1.id,
            checked_at=T0,
            status=DeviceStatus.ONLINE,
            latency_ms=5.0,
            packet_loss_percent=0.0,
        )
    )
    history_repo.add(
        MonitoringResult(
            device_id=d2.id,
            checked_at=T0 + timedelta(seconds=10),
            status=DeviceStatus.OFFLINE,
            packet_loss_percent=100.0,
            error_message="Down",
        )
    )
    device_repo.delete(d2.id)

    archived_hist = svc.get_device_history(d2.id)
    assert len(archived_hist) == 1
    assert archived_hist[0].status is DeviceStatus.OFFLINE

    view = svc.get_device_history_view(d2.id)
    assert view.device.is_archived is True
    assert view.count == 1

    all_including = svc.get_all_history(include_archived=True)
    assert [r.device_id for r in all_including] == [d2.id, d1.id]

    all_active_only = svc.get_all_history(include_archived=False)
    assert [r.device_id for r in all_active_only] == [d1.id]


def test_invalid_time_range_and_limit_raise_validation_error(device_repo, history_repo):
    svc = HistoryService(history_repo, device_repo)
    dev = device_repo.add(Device(name="Router", address="192.168.1.1"))
    assert dev.id is not None

    with pytest.raises(ValidationError):
        svc.get_device_history(dev.id, since=T0, until=T0)
    with pytest.raises(ValidationError):
        svc.get_device_history(dev.id, since=T0 + timedelta(minutes=1), until=T0)
    with pytest.raises(ValidationError):
        svc.get_device_history(dev.id, since=datetime(2026, 3, 20, 12, 0, 0), until=T0)
    with pytest.raises(ValidationError):
        svc.get_device_history(dev.id, limit=0)
