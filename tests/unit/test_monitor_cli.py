"""Tests for the manual monitoring CLI: python -m netpulse.monitor."""

from datetime import UTC, datetime

from netpulse.core import ConnectivityResult, Device, DeviceStatus
from netpulse.monitor.__main__ import EXIT_ERROR, EXIT_INVALID_INPUT, EXIT_OK, format_event, main
from netpulse.monitor.events import MonitorEvent, MonitorEventKind
from netpulse.storage import Database, DeviceRepository, MonitoringHistoryRepository

NOW = datetime(2026, 3, 15, 12, 0, 0, tzinfo=UTC)


def make_fake_checker_factory():
    class FakeChecker:
        def check(self, target: str) -> ConnectivityResult:
            return ConnectivityResult(
                target=target,
                status=DeviceStatus.ONLINE,
                checked_at=NOW,
                resolved_ip="192.168.1.1",
                latency_ms=8.5,
                packet_loss_percent=0.0,
            )

    def factory(*, attempts: int, timeout_seconds: int):
        return FakeChecker()

    return factory


def test_format_event_variants_are_ascii():
    conn = ConnectivityResult(
        target="192.168.1.1",
        status=DeviceStatus.ONLINE,
        checked_at=NOW,
        resolved_ip="192.168.1.1",
        latency_ms=None,
        latency_below_ms=1.0,
        packet_loss_percent=0.0,
    )
    res = conn.to_monitoring_result(1)
    ev_check = MonitorEvent(
        kind=MonitorEventKind.CHECK_COMPLETED,
        device_id=1,
        timestamp=NOW,
        generation=1,
        result=res,
        connectivity_result=conn,
        current_status=DeviceStatus.ONLINE,
    )
    line = format_event(ev_check)
    assert line.isascii()
    assert "CHECK_COMPLETED" in line
    assert "latency=<1ms" in line
    assert "loss=0%" in line

    ev_change = MonitorEvent(
        kind=MonitorEventKind.STATUS_CHANGED,
        device_id=1,
        timestamp=NOW,
        generation=1,
        previous_status=DeviceStatus.ONLINE,
        current_status=DeviceStatus.OFFLINE,
    )
    assert "ONLINE -> OFFLINE" in format_event(ev_change)

    ev_err = MonitorEvent(
        kind=MonitorEventKind.WORKER_ERROR,
        device_id=1,
        timestamp=NOW,
        generation=1,
        error_message="StorageError: busy",
    )
    assert "StorageError: busy" in format_event(ev_err)


def test_cli_runs_against_explicit_temp_db_and_saves_results(tmp_path, capsys):
    db_path = tmp_path / "cli_monitor.db"
    db = Database(db_path)
    db.initialize()
    device = DeviceRepository(db).add(
        Device(name="Router", address="192.168.1.1", interval_seconds=1)
    )
    assert device.id is not None

    code = main(
        ["--db", str(db_path), "--duration", "0.35"],
        checker_factory=make_fake_checker_factory(),
    )
    assert code == EXIT_OK
    out = capsys.readouterr().out
    assert "Monitoring 1 device(s)" in out
    assert "CHECK_COMPLETED" in out

    history = MonitoringHistoryRepository(db).get_history(device.id)
    assert len(history) >= 1
    assert history[0].status is DeviceStatus.ONLINE
    assert history[0].latency_ms == 8.5


def test_cli_monitors_specific_device_id_only(tmp_path):
    db_path = tmp_path / "cli_single.db"
    db = Database(db_path)
    db.initialize()
    repo = DeviceRepository(db)
    d1 = repo.add(Device(name="Router1", address="192.168.1.1", interval_seconds=1))
    d2 = repo.add(Device(name="Router2", address="192.168.1.2", interval_seconds=1))
    assert d1.id is not None and d2.id is not None

    code = main(
        ["--db", str(db_path), "--device-id", str(d1.id), "--duration", "0.3"],
        checker_factory=make_fake_checker_factory(),
    )
    assert code == EXIT_OK
    history_repo = MonitoringHistoryRepository(db)
    assert len(history_repo.get_history(d1.id)) >= 1
    assert history_repo.get_history(d2.id) == []


def test_cli_returns_error_when_no_enabled_devices(tmp_path, capsys):
    db_path = tmp_path / "empty.db"
    db = Database(db_path)
    db.initialize()

    code = main(
        ["--db", str(db_path), "--duration", "0.2"],
        checker_factory=make_fake_checker_factory(),
    )
    assert code == EXIT_ERROR
    assert "No active enabled devices" in capsys.readouterr().err


def test_cli_rejects_invalid_duration(tmp_path, capsys):
    db_path = tmp_path / "invalid.db"
    code = main(
        ["--db", str(db_path), "--duration", "0"],
        checker_factory=make_fake_checker_factory(),
    )
    assert code == EXIT_INVALID_INPUT
    assert "--duration" in capsys.readouterr().err
