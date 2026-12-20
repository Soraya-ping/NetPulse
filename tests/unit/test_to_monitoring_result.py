"""Tests for ConnectivityResult.to_monitoring_result(device_id)."""

from datetime import UTC, datetime

import pytest

from netpulse.core import (
    ConnectivityResult,
    DeviceStatus,
    FailureKind,
    MonitoringResult,
    ValidationError,
)

NOW = datetime(2026, 3, 15, 12, 0, 0, tzinfo=UTC)


def test_online_result_preserves_exact_latency_and_fields():
    conn = ConnectivityResult(
        target="192.168.1.1",
        status=DeviceStatus.ONLINE,
        checked_at=NOW,
        resolved_ip="192.168.1.1",
        latency_ms=14.25,
        packet_loss_percent=0.0,
    )
    res = conn.to_monitoring_result(7)
    assert isinstance(res, MonitoringResult)
    assert res.id is None
    assert res.device_id == 7
    assert res.checked_at == NOW
    assert res.status is DeviceStatus.ONLINE
    assert res.latency_ms == 14.25
    assert res.packet_loss_percent == 0.0
    assert res.error_message is None


def test_sub_millisecond_latency_keeps_latency_ms_none():
    conn = ConnectivityResult(
        target="127.0.0.1",
        status=DeviceStatus.ONLINE,
        checked_at=NOW,
        resolved_ip="127.0.0.1",
        latency_ms=None,
        latency_below_ms=1.0,
        packet_loss_percent=0.0,
    )
    res = conn.to_monitoring_result(3)
    assert res.status is DeviceStatus.ONLINE
    assert res.latency_ms is None
    assert res.packet_loss_percent == 0.0


def test_degraded_result_conversion():
    conn = ConnectivityResult(
        target="router.local",
        status=DeviceStatus.DEGRADED,
        checked_at=NOW,
        resolved_ip="10.0.0.1",
        latency_ms=22.5,
        packet_loss_percent=50.0,
    )
    res = conn.to_monitoring_result(2)
    assert res.status is DeviceStatus.DEGRADED
    assert res.latency_ms == 22.5
    assert res.packet_loss_percent == 50.0
    assert res.error_message is None


def test_offline_result_conversion():
    conn = ConnectivityResult(
        target="10.0.0.99",
        status=DeviceStatus.OFFLINE,
        checked_at=NOW,
        resolved_ip="10.0.0.99",
        packet_loss_percent=100.0,
        failure_kind=FailureKind.NO_REPLY,
        error_message="No ping reply received",
    )
    res = conn.to_monitoring_result(5)
    assert res.status is DeviceStatus.OFFLINE
    assert res.latency_ms is None
    assert res.packet_loss_percent == 100.0
    assert res.error_message == "No ping reply received"


def test_unknown_dns_failure_conversion():
    conn = ConnectivityResult(
        target="missing.invalid",
        status=DeviceStatus.UNKNOWN,
        checked_at=NOW,
        failure_kind=FailureKind.DNS_FAILURE,
        error_message="Could not resolve hostname",
    )
    res = conn.to_monitoring_result(9)
    assert res.status is DeviceStatus.UNKNOWN
    assert res.latency_ms is None
    assert res.packet_loss_percent is None
    assert res.error_message == "Could not resolve hostname"


@pytest.mark.parametrize("bad_id", [0, -1, True, False, "1", None, 1.5])
def test_invalid_device_id_raises_validation_error(bad_id):
    conn = ConnectivityResult(
        target="8.8.8.8",
        status=DeviceStatus.ONLINE,
        checked_at=NOW,
        resolved_ip="8.8.8.8",
        latency_ms=5.0,
        packet_loss_percent=0.0,
    )
    with pytest.raises(ValidationError):
        conn.to_monitoring_result(bad_id)
