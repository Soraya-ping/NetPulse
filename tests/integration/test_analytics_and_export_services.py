"""Integration tests for M6 AnalyticsService and ExportService backed by SQLite."""

from __future__ import annotations

import csv
from datetime import UTC, datetime, timedelta

import pytest

from netpulse.application import (
    CSV_COLUMNS,
    ApplicationLifecycleError,
    ExportError,
    ExportFileExistsError,
    NetPulseApplication,
)
from netpulse.core.errors import ValidationError
from netpulse.core.models import DeviceStatus, MonitoringResult


def test_analytics_service_filters_date_range_and_supports_archived_devices(tmp_path):
    base = datetime(2026, 6, 1, 0, 0, 0, tzinfo=UTC)
    with NetPulseApplication(data_dir=tmp_path) as app:
        router = app.devices.add_device(name="Router", address="192.168.1.1")
        nas = app.devices.add_device(name="NAS", address="192.168.1.2")
        assert router.id is not None and nas.id is not None

        app._history_repo.add_many(
            [
                MonitoringResult(
                    device_id=router.id,
                    checked_at=base + timedelta(hours=1),
                    status=DeviceStatus.ONLINE,
                    latency_ms=10.0,
                    packet_loss_percent=0.0,
                ),
                MonitoringResult(
                    device_id=router.id,
                    checked_at=base + timedelta(hours=2),
                    status=DeviceStatus.DEGRADED,
                    latency_ms=40.0,
                    packet_loss_percent=25.0,
                ),
                MonitoringResult(
                    device_id=router.id,
                    checked_at=base + timedelta(hours=3),
                    status=DeviceStatus.OFFLINE,
                    latency_ms=None,
                    packet_loss_percent=100.0,
                    error_message="Timed out",
                ),
                MonitoringResult(
                    device_id=nas.id,
                    checked_at=base + timedelta(hours=2),
                    status=DeviceStatus.ONLINE,
                    latency_ms=5.0,
                    packet_loss_percent=0.0,
                ),
            ]
        )

        # Inclusive since (+1h), exclusive until (+3h) => includes +1h and +2h only
        window_report = app.analytics.get_device_analytics(
            router.id,
            since=base + timedelta(hours=1),
            until=base + timedelta(hours=3),
        )
        assert window_report.raw_point_count == 2
        assert window_report.summary.availability_percent == pytest.approx(100.0)
        assert window_report.summary.avg_latency_ms == pytest.approx(25.0)
        assert window_report.summary.avg_packet_loss_percent == pytest.approx(12.5)

        # Archive router; its analytics must remain queryable
        app.devices.archive_device(router.id)
        archived_report = app.analytics.get_device_analytics(router.id)
        assert archived_report.device is not None and archived_report.device.is_archived is True
        assert archived_report.summary.total_checks == 3
        assert archived_report.summary.availability_percent == pytest.approx((2 / 3) * 100.0)

        # Overall active analytics excludes archived router
        overall = app.analytics.get_overall_analytics(include_archived=False)
        assert overall.device is None
        assert overall.summary.total_checks == 1
        assert overall.summary.avg_latency_ms == pytest.approx(5.0)


def test_export_service_csv_columns_and_overwrite_protection(tmp_path):
    base = datetime(2026, 6, 2, 8, 0, 0, tzinfo=UTC)
    with NetPulseApplication(data_dir=tmp_path) as app:
        dev = app.devices.add_device(name="Gateway", address="10.0.0.1")
        assert dev.id is not None
        app._history_repo.add_many(
            [
                MonitoringResult(
                    device_id=dev.id,
                    checked_at=base,
                    status=DeviceStatus.ONLINE,
                    latency_ms=8.5,
                    packet_loss_percent=0.0,
                ),
                MonitoringResult(
                    device_id=dev.id,
                    checked_at=base + timedelta(minutes=5),
                    status=DeviceStatus.OFFLINE,
                    latency_ms=None,
                    packet_loss_percent=100.0,
                    error_message="Request timed out",
                ),
            ]
        )

        out_csv = tmp_path / "exports" / "gateway.csv"
        res = app.export.export_device_history_csv(dev.id, out_csv)
        assert res.path == out_csv
        assert res.row_count == 2
        assert res.overwritten is False

        with out_csv.open("r", encoding="utf-8", newline="") as f:
            rows = list(csv.reader(f))

        assert tuple(rows[0]) == CSV_COLUMNS
        assert len(rows) == 3
        assert rows[1][2] == "Gateway"
        assert rows[1][3] == "10.0.0.1"
        assert rows[1][4] == "false"
        assert rows[1][6] == "online"
        assert rows[1][7] == "8.5"
        assert rows[1][8] == "0"
        assert rows[2][6] == "offline"
        assert rows[2][7] == ""
        assert rows[2][9] == "Request timed out"

        # Overwrite protection rejects replacing existing file by default
        with pytest.raises(ExportFileExistsError):
            app.export.export_device_history_csv(dev.id, out_csv, overwrite=False)

        # Explicit overwrite succeeds
        res2 = app.export.export_device_history_csv(
            dev.id,
            out_csv,
            since=base + timedelta(minutes=1),
            overwrite=True,
        )
        assert res2.overwritten is True
        assert res2.row_count == 1

        # Directory path is rejected
        with pytest.raises(ExportError):
            app.export.export_device_history_csv(dev.id, tmp_path / "exports", overwrite=True)

        # Naive timestamp is rejected
        with pytest.raises(ValidationError):
            app.export.export_device_history_csv(
                dev.id,
                tmp_path / "bad.csv",
                since=datetime(2026, 6, 2, 8, 0, 0),
            )

    # Closed application rejects analytics/export service access
    with pytest.raises(ApplicationLifecycleError):
        _ = app.analytics
    with pytest.raises(ApplicationLifecycleError):
        _ = app.export
