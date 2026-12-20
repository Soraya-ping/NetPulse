"""Unit tests for M6 analytics summary math and time-series downsampling."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from netpulse.application.analytics_service import (
    build_time_series,
    compute_analytics_summary,
)
from netpulse.core.errors import ValidationError
from netpulse.core.models import DeviceStatus, MonitoringResult


def _make_result(
    offset_seconds: int,
    status: DeviceStatus,
    *,
    latency_ms: float | None = None,
    packet_loss_percent: float | None = None,
    result_id: int | None = None,
    device_id: int = 1,
) -> MonitoringResult:
    base = datetime(2026, 6, 1, 12, 0, 0, tzinfo=UTC)
    return MonitoringResult(
        id=result_id,
        device_id=device_id,
        checked_at=base + timedelta(seconds=offset_seconds),
        status=status,
        latency_ms=latency_ms,
        packet_loss_percent=packet_loss_percent,
    )


def test_compute_analytics_summary_empty():
    summary = compute_analytics_summary([])
    assert summary.total_checks == 0
    assert summary.known_status_checks == 0
    assert summary.availability_percent is None
    assert summary.latency_sample_count == 0
    assert summary.avg_latency_ms is None
    assert summary.p95_latency_ms is None
    assert summary.packet_loss_sample_count == 0
    assert summary.avg_packet_loss_percent is None
    assert summary.first_checked_at is None
    assert summary.last_checked_at is None


def test_compute_analytics_summary_excludes_unknown_and_none_samples():
    results = [
        _make_result(0, DeviceStatus.ONLINE, latency_ms=10.0, packet_loss_percent=0.0),
        _make_result(60, DeviceStatus.DEGRADED, latency_ms=50.0, packet_loss_percent=25.0),
        _make_result(120, DeviceStatus.OFFLINE, latency_ms=None, packet_loss_percent=100.0),
        _make_result(180, DeviceStatus.ONLINE, latency_ms=20.0, packet_loss_percent=0.0),
        _make_result(240, DeviceStatus.UNKNOWN, latency_ms=None, packet_loss_percent=None),
    ]
    summary = compute_analytics_summary(results)

    assert summary.total_checks == 5
    assert summary.online_checks == 2
    assert summary.degraded_checks == 1
    assert summary.offline_checks == 1
    assert summary.unknown_checks == 1
    assert summary.known_status_checks == 4
    # (2 online + 1 degraded) / 4 known = 75.0%
    assert summary.availability_percent == pytest.approx(75.0)

    # Latency over [10.0, 20.0, 50.0] only
    assert summary.latency_sample_count == 3
    assert summary.min_latency_ms == pytest.approx(10.0)
    assert summary.max_latency_ms == pytest.approx(50.0)
    assert summary.avg_latency_ms == pytest.approx(80.0 / 3.0)
    assert summary.p95_latency_ms == pytest.approx(47.0)

    # Packet loss over [0.0, 25.0, 100.0, 0.0] only
    assert summary.packet_loss_sample_count == 4
    assert summary.min_packet_loss_percent == pytest.approx(0.0)
    assert summary.max_packet_loss_percent == pytest.approx(100.0)
    assert summary.avg_packet_loss_percent == pytest.approx(31.25)

    assert summary.first_checked_at == results[0].checked_at
    assert summary.last_checked_at == results[-1].checked_at


def test_compute_analytics_summary_all_unknown_returns_none_availability():
    results = [
        _make_result(0, DeviceStatus.UNKNOWN),
        _make_result(30, DeviceStatus.UNKNOWN),
    ]
    summary = compute_analytics_summary(results)
    assert summary.known_status_checks == 0
    assert summary.availability_percent is None


def test_build_time_series_preserves_order_without_downsampling():
    r2 = _make_result(60, DeviceStatus.DEGRADED, latency_ms=25.0, packet_loss_percent=20.0)
    r1 = _make_result(0, DeviceStatus.ONLINE, latency_ms=10.0, packet_loss_percent=0.0)
    series, downsampled = build_time_series([r2, r1], max_points=10)

    assert downsampled is False
    assert len(series) == 2
    assert series[0].timestamp == r1.checked_at
    assert series[0].availability_value == 100.0
    assert series[1].timestamp == r2.checked_at
    assert series[1].availability_value == 100.0


def test_build_time_series_downsamples_large_datasets_and_keeps_endpoints():
    results = [
        _make_result(
            i * 10,
            DeviceStatus.OFFLINE if i == 50 else DeviceStatus.ONLINE,
            latency_ms=None if i == 50 else float(i + 1),
            packet_loss_percent=100.0 if i == 50 else 0.0,
            result_id=i + 1,
        )
        for i in range(100)
    ]

    series, downsampled = build_time_series(results, max_points=12)

    assert downsampled is True
    assert len(series) == 12
    assert series[0].timestamp == results[0].checked_at
    assert series[0].latency_ms == pytest.approx(1.0)
    assert series[-1].timestamp == results[-1].checked_at
    assert series[-1].latency_ms == pytest.approx(100.0)
    assert sum(p.sample_count for p in series) == 100
    # Worst-status aggregation must preserve the offline outage inside its bucket.
    assert any(p.status is DeviceStatus.OFFLINE for p in series)


def test_build_time_series_rejects_invalid_max_points():
    with pytest.raises(ValidationError):
        build_time_series([], max_points=1)
    with pytest.raises(ValidationError):
        build_time_series([], max_points=True)  # type: ignore[arg-type]
