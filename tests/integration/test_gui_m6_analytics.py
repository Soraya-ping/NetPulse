"""Headless GUI integration tests for M6 AnalyticsView, CSV export, and shutdown safety."""

from __future__ import annotations

import importlib
import sys
import threading
from datetime import UTC, datetime, timedelta

import pytest
from tests.integration.test_gui_app import _build_fake_ctk, _FakeChecker

from netpulse.application import NetPulseApplication
from netpulse.core.models import DeviceStatus, MonitoringResult
from netpulse.gui.controllers import TaskOutcome
from netpulse.gui.formatters import TIME_RANGE_ALL_TIME


@pytest.fixture()
def gui_m6_env(tmp_path, monkeypatch):
    fake_ctk = _build_fake_ctk()
    fake_ctk.get_appearance_mode = lambda: "Dark"
    monkeypatch.setitem(sys.modules, "customtkinter", fake_ctk)

    gui_modules = [
        "netpulse.gui.widgets.status_badge",
        "netpulse.gui.widgets.metric_card",
        "netpulse.gui.widgets.data_table",
        "netpulse.gui.widgets.analytics_chart",
        "netpulse.gui.widgets",
        "netpulse.gui.dialogs.device_dialog",
        "netpulse.gui.dialogs",
        "netpulse.gui.views.base_view",
        "netpulse.gui.views.dashboard_view",
        "netpulse.gui.views.devices_view",
        "netpulse.gui.views.connectivity_view",
        "netpulse.gui.views.history_view",
        "netpulse.gui.views.analytics_view",
        "netpulse.gui.views.settings_view",
        "netpulse.gui.views",
        "netpulse.gui.app",
    ]
    for name in gui_modules:
        sys.modules.pop(name, None)

    app_mod = importlib.import_module("netpulse.gui.app")
    backend = NetPulseApplication(
        data_dir=tmp_path,
        checker=_FakeChecker(DeviceStatus.ONLINE),
    )
    window = app_mod.NetPulseWindow(backend)
    yield fake_ctk, backend, window
    if not window.is_closing:
        window.on_close()
    if not backend.is_closed:
        backend.shutdown()


def test_analytics_view_navigation_metrics_and_stale_result_protection(gui_m6_env):
    _, backend, window = gui_m6_env
    d1 = backend.devices.add_device(name="Router", address="192.168.1.1")
    d2 = backend.devices.add_device(name="Server", address="192.168.1.2")
    assert d1.id is not None and d2.id is not None

    now = datetime.now(UTC)
    backend._history_repo.add_many(
        [
            MonitoringResult(
                device_id=d1.id,
                checked_at=now - timedelta(minutes=10),
                status=DeviceStatus.ONLINE,
                latency_ms=10.0,
                packet_loss_percent=0.0,
            ),
            MonitoringResult(
                device_id=d1.id,
                checked_at=now - timedelta(minutes=5),
                status=DeviceStatus.OFFLINE,
                latency_ms=None,
                packet_loss_percent=100.0,
            ),
            MonitoringResult(
                device_id=d2.id,
                checked_at=now - timedelta(minutes=2),
                status=DeviceStatus.ONLINE,
                latency_ms=2.0,
                packet_loss_percent=0.0,
            ),
        ]
    )

    window.navigate("analytics")
    assert window.active_page == "analytics"
    view = window._views["analytics"]
    view.range_var.set(TIME_RANGE_ALL_TIME)
    req_id = view.request_analytics_refresh()
    assert req_id is not None
    assert view._analytics_runner.wait_idle(timeout=2.0) is True
    view._poll_analytics_worker()

    assert view.card_checks._value_label.kwargs["text"] == "3"
    assert view.card_availability._value_label.kwargs["text"] == "66.7%"

    # Simulate a stale older request arriving after a newer filter selection
    stale_report = backend.analytics.get_device_analytics(d1.id)
    stale_outcome = TaskOutcome(request_id=req_id - 1, result=stale_report)
    assert view.apply_analytics_outcome(stale_outcome) is False
    # KPI cards must still show the newer 3-check report, not the stale 2-check report
    assert view.card_checks._value_label.kwargs["text"] == "3"


def test_analytics_view_csv_export_overwrite_protection_and_confirm(gui_m6_env, tmp_path):
    _, backend, window = gui_m6_env
    dev = backend.devices.add_device(name="Router", address="192.168.1.1")
    assert dev.id is not None
    backend._history_repo.add(
        MonitoringResult(
            device_id=dev.id,
            checked_at=datetime.now(UTC) - timedelta(minutes=1),
            status=DeviceStatus.ONLINE,
            latency_ms=6.0,
            packet_loss_percent=0.0,
        )
    )

    existing_file = tmp_path / "existing.csv"
    existing_file.write_text("do-not-overwrite", encoding="utf-8")

    window.navigate("analytics")
    view = window._views["analytics"]
    view.range_var.set(TIME_RANGE_ALL_TIME)
    view._save_dialog_fn = lambda **_kw: str(existing_file)

    # Decline overwrite -> file remains untouched
    view._confirm_overwrite_fn = lambda _t, _m: False
    view.prompt_export_csv()
    assert existing_file.read_text(encoding="utf-8") == "do-not-overwrite"
    assert "cancelled" in view.feedback_label.kwargs["text"].lower()

    # Confirm overwrite -> background export writes CSV
    view._confirm_overwrite_fn = lambda _t, _m: True
    view.prompt_export_csv()
    assert view._export_runner.wait_idle(timeout=2.0) is True
    view._poll_export_worker()
    assert "Exported 1 row(s)" in view.feedback_label.kwargs["text"]
    assert "Router" in existing_file.read_text(encoding="utf-8")


def test_background_analytics_and_export_cannot_update_destroyed_widgets_after_close(
    gui_m6_env, tmp_path
):
    _, backend, window = gui_m6_env
    dev = backend.devices.add_device(name="Edge", address="10.0.0.5")
    assert dev.id is not None

    window.navigate("analytics")
    view = window._views["analytics"]

    gate = threading.Event()
    started = threading.Event()

    def slow_analytics(_cancel):
        started.set()
        gate.wait(timeout=2.0)
        return backend.analytics.get_overall_analytics()

    req_id = view._analytics_runner.submit(slow_analytics)
    assert req_id is not None
    assert started.wait(timeout=1.0)

    # Close window while background work is still running
    window.on_close()
    assert window.is_closing is True
    assert view.is_alive() is False
    assert view._analytics_runner.is_closed is True
    assert view._export_runner.is_closed is True

    # Release background thread and verify polling / outcome delivery are safe no-ops
    gate.set()
    assert view._analytics_runner.wait_idle(timeout=2.0) is True
    view._poll_analytics_worker()
    view._poll_export_worker()
    assert view.apply_analytics_outcome(TaskOutcome(request_id=req_id, result=None)) is False
    assert view.apply_export_outcome(TaskOutcome(request_id=1, result=None)) is False
    assert view.start_export(tmp_path / "never.csv", device_id=dev.id) is None
