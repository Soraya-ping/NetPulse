"""Headless integration tests for the M5 CustomTkinter GUI using mocked CTk widgets."""

from __future__ import annotations

import importlib
import sys
import types
from datetime import UTC, datetime

import pytest

from netpulse.app import main
from netpulse.application import NetPulseApplication, ThemeMode
from netpulse.core.connectivity import ConnectivityResult, FailureKind
from netpulse.core.models import DeviceStatus, MonitoringResult
from netpulse.gui.controllers import CheckOutcome
from netpulse.gui.formatters import DeviceFormData


def _build_fake_ctk() -> types.ModuleType:
    """Create a minimal in-memory CustomTkinter stub for headless testing."""
    mod = types.ModuleType("customtkinter")
    mod.appearance_modes = []
    mod.color_themes = []

    def set_appearance_mode(mode: str) -> None:
        mod.appearance_modes.append(mode)

    def set_default_color_theme(theme: str) -> None:
        mod.color_themes.append(theme)

    mod.set_appearance_mode = set_appearance_mode
    mod.set_default_color_theme = set_default_color_theme

    class _Var:
        def __init__(self, value=None) -> None:
            self._value = value

        def get(self):
            return self._value

        def set(self, value) -> None:
            self._value = value

    class _Widget:
        def __init__(self, master=None, **kwargs) -> None:
            self.master = master
            self.kwargs = dict(kwargs)
            self._children: list[_Widget] = []
            self._exists = True
            self._bindings: dict[str, object] = {}
            self._after_jobs: dict[str, tuple[int, object]] = {}
            self._next_job = 1
            self._protocols: dict[str, object] = {}
            self._window_title = ""
            self._geometry = ""
            self._minsize = (0, 0)
            self._gridded = False
            if isinstance(master, _Widget):
                master._children.append(self)

        def grid(self, *_args, **_kwargs) -> None:
            self._gridded = True

        def grid_remove(self) -> None:
            self._gridded = False

        def grid_columnconfigure(self, *_args, **_kwargs) -> None:
            pass

        def grid_rowconfigure(self, *_args, **_kwargs) -> None:
            pass

        def grid_propagate(self, *_args, **_kwargs) -> None:
            pass

        def configure(self, **kwargs) -> None:
            self.kwargs.update(kwargs)

        def bind(self, event: str, func) -> None:
            self._bindings[event] = func

        def winfo_children(self) -> list[_Widget]:
            return list(self._children)

        def winfo_exists(self) -> bool:
            return self._exists

        def after(self, delay_ms: int, callback) -> str:
            job_id = f"job-{self._next_job}"
            self._next_job += 1
            self._after_jobs[job_id] = (delay_ms, callback)
            return job_id

        def after_cancel(self, job_id: str) -> None:
            self._after_jobs.pop(job_id, None)

        def title(self, text: str) -> None:
            self._window_title = text

        def geometry(self, spec: str) -> None:
            self._geometry = spec

        def minsize(self, width: int, height: int) -> None:
            self._minsize = (width, height)

        def resizable(self, *_args) -> None:
            pass

        def transient(self, *_args) -> None:
            pass

        def grab_set(self) -> None:
            pass

        def protocol(self, name: str, func) -> None:
            self._protocols[name] = func

        def destroy(self) -> None:
            self._exists = False
            if isinstance(self.master, _Widget) and self in self.master._children:
                self.master._children.remove(self)

        def mainloop(self) -> None:
            pass

    class _Entry(_Widget):
        def __init__(self, master=None, **kwargs) -> None:
            super().__init__(master, **kwargs)
            self._text = ""

        def get(self) -> str:
            return self._text

        def insert(self, index: int, text: str) -> None:
            self._text = self._text[:index] + text + self._text[index:]

        def delete(self, start: int, end: str | int) -> None:
            if end == "end":
                self._text = self._text[:start]
            else:
                self._text = self._text[:start] + self._text[int(end) :]

    class _OptionMenu(_Widget):
        def __init__(self, master=None, variable=None, values=None, command=None, **kwargs):
            super().__init__(master, values=values or [], command=command, **kwargs)
            self._variable = variable

    mod.CTk = _Widget
    mod.CTkToplevel = _Widget
    mod.CTkFrame = _Widget
    mod.CTkScrollableFrame = _Widget
    mod.CTkLabel = _Widget
    mod.CTkButton = _Widget
    mod.CTkEntry = _Entry
    mod.CTkCheckBox = _Widget
    mod.CTkOptionMenu = _OptionMenu
    mod.StringVar = _Var
    mod.BooleanVar = _Var
    return mod


class _FakeChecker:
    def __init__(self, status: DeviceStatus = DeviceStatus.ONLINE) -> None:
        self._status = status

    def check(self, target: str) -> ConnectivityResult:
        now = datetime.now(UTC)
        if self._status is DeviceStatus.ONLINE:
            return ConnectivityResult(
                target=target,
                resolved_ip="192.0.2.10",
                status=DeviceStatus.ONLINE,
                latency_ms=9.4,
                packet_loss_percent=0.0,
                checked_at=now,
            )
        return ConnectivityResult(
            target=target,
            resolved_ip="192.0.2.10",
            status=DeviceStatus.OFFLINE,
            packet_loss_percent=100.0,
            failure_kind=FailureKind.NO_REPLY,
            error_message="No reply",
            checked_at=now,
        )


@pytest.fixture()
def gui_env(tmp_path, monkeypatch):
    """Install the fake CustomTkinter module and reload GUI modules cleanly."""
    fake_ctk = _build_fake_ctk()
    monkeypatch.setitem(sys.modules, "customtkinter", fake_ctk)

    gui_modules = [
        "netpulse.gui.widgets.status_badge",
        "netpulse.gui.widgets.metric_card",
        "netpulse.gui.widgets.data_table",
        "netpulse.gui.widgets",
        "netpulse.gui.dialogs.device_dialog",
        "netpulse.gui.dialogs",
        "netpulse.gui.views.base_view",
        "netpulse.gui.views.dashboard_view",
        "netpulse.gui.views.devices_view",
        "netpulse.gui.views.connectivity_view",
        "netpulse.gui.views.history_view",
        "netpulse.gui.views.settings_view",
        "netpulse.gui.views",
        "netpulse.gui.app",
    ]
    for name in gui_modules:
        sys.modules.pop(name, None)

    app_mod = importlib.import_module("netpulse.gui.app")
    dialog_mod = importlib.import_module("netpulse.gui.dialogs.device_dialog")
    backend = NetPulseApplication(
        data_dir=tmp_path,
        checker=_FakeChecker(DeviceStatus.ONLINE),
    )
    window = app_mod.NetPulseWindow(backend)
    yield fake_ctk, app_mod, dialog_mod, backend, window
    if not window.is_closing:
        window.on_close()
    if not backend.is_closed:
        backend.shutdown()


def test_window_initializes_dark_by_default_and_schedules_jobs(gui_env):
    fake_ctk, _, _, _, window = gui_env
    assert window._window_title == "NetPulse"
    assert window._minsize == (960, 620)
    assert fake_ctk.appearance_modes[0] == "dark"
    assert window.active_page == "dashboard"
    assert window._event_poll_job is not None
    assert window._refresh_job is not None


def test_navigation_switches_between_all_pages(gui_env):
    _, _, _, _, window = gui_env
    for page in ("devices", "connectivity", "history", "settings", "dashboard"):
        window.navigate(page)
        assert window.active_page == page
        assert window._views[page]._is_active is True


def test_dashboard_handles_empty_db_and_real_data(gui_env):
    _, _, _, backend, window = gui_env
    dash = window._views["dashboard"]

    assert dash.card_total._value_label.kwargs["text"] == "0"
    assert dash.card_availability._value_label.kwargs["text"] == "--"

    d1 = backend.devices.add_device(name="Router", address="192.168.1.1")
    d2 = backend.devices.add_device(name="NAS", address="192.168.1.2")
    assert d1.id is not None and d2.id is not None

    now = datetime.now(UTC)
    backend._history_repo.add(
        MonitoringResult(
            device_id=d1.id,
            checked_at=now,
            status=DeviceStatus.ONLINE,
            latency_ms=4.2,
            packet_loss_percent=0.0,
        )
    )
    backend._history_repo.add(
        MonitoringResult(
            device_id=d2.id,
            checked_at=now,
            status=DeviceStatus.OFFLINE,
            latency_ms=None,
            packet_loss_percent=100.0,
            error_message="Timed out",
        )
    )

    dash.refresh_data()
    assert dash.card_total._value_label.kwargs["text"] == "2"
    assert dash.card_online._value_label.kwargs["text"] == "1"
    assert dash.card_offline._value_label.kwargs["text"] == "1"
    assert dash.card_availability._value_label.kwargs["text"] == "50.0%"
    assert len(dash.overview_table._rows_data) == 2
    assert len(dash.activity_table._rows_data) == 2


def test_devices_view_crud_enable_disable_archive_preserves_history(gui_env):
    _, _, _, backend, window = gui_env
    window.navigate("devices")
    devices_view = window._views["devices"]

    devices_view.disable_selected()
    assert "Select a device" in devices_view.feedback_label.kwargs["text"]

    created = devices_view.submit_add_device(
        DeviceFormData(name="Core Switch", address="10.0.0.1", interval_seconds=30, enabled=True)
    )
    assert created.id is not None
    assert len(devices_view.table._rows_data) == 1

    backend._history_repo.add(
        MonitoringResult(
            device_id=created.id,
            checked_at=datetime.now(UTC),
            status=DeviceStatus.ONLINE,
            latency_ms=2.0,
            packet_loss_percent=0.0,
        )
    )

    devices_view.table.select_key(created.id)
    devices_view.submit_edit_device(
        created.id,
        DeviceFormData(name="Core Switch 1", address="10.0.0.1", interval_seconds=45, enabled=True),
    )
    assert backend.devices.get_device(created.id).name == "Core Switch 1"

    devices_view.disable_selected()
    assert backend.devices.get_device(created.id).enabled is False

    devices_view.enable_selected()
    assert backend.devices.get_device(created.id).enabled is True

    devices_view.archive_device(created.id, "Core Switch 1")
    assert backend.devices.list_devices(include_archived=False) == []

    # History view must still display archived device and its preserved records
    window.navigate("history")
    history_view = window._views["history"]
    assert "[Archived]" in history_view.device_var.get()
    assert len(history_view.table._rows_data) == 1


def test_device_dialog_validates_inline_and_submits(gui_env):
    _, _, dialog_mod, _, window = gui_env
    submitted: list[DeviceFormData] = []
    dlg = dialog_mod.DeviceDialog(window, on_submit=submitted.append)

    dlg.address_entry.insert(0, "192.168.1.50")
    dlg._handle_submit()
    assert submitted == []
    assert "Device name is required" in dlg.error_label.kwargs["text"]
    assert dlg.winfo_exists() is True

    dlg.name_entry.insert(0, "Printer")
    dlg._handle_submit()
    assert len(submitted) == 1
    assert submitted[0].name == "Printer"
    assert dlg.winfo_exists() is False


def test_connectivity_view_handles_validation_and_outcome_rendering(gui_env):
    _, _, _, _, window = gui_env
    window.navigate("connectivity")
    conn_view = window._views["connectivity"]

    conn_view.target_entry.insert(0, "bad target!!")
    conn_view.start_check()
    assert conn_view.status_message.kwargs["text"] != ""
    assert conn_view.check_btn.kwargs.get("state") != "disabled"

    outcome = CheckOutcome(
        request_id=1,
        target="8.8.8.8",
        result=ConnectivityResult(
            target="8.8.8.8",
            resolved_ip="8.8.8.8",
            status=DeviceStatus.ONLINE,
            latency_ms=12.5,
            packet_loss_percent=0.0,
            checked_at=datetime.now(UTC),
        ),
    )
    conn_view.apply_outcome(outcome)
    assert conn_view.status_badge.kwargs["text"] == "ONLINE"
    assert conn_view._value_labels["resolved_ip"].kwargs["text"] == "8.8.8.8"
    assert conn_view._value_labels["latency"].kwargs["text"] == "12.5 ms"
    assert conn_view._value_labels["packet_loss"].kwargs["text"] == "0%"


def test_settings_view_saves_and_does_not_overwrite_corrupted_file(gui_env):
    fake_ctk, _, _, backend, window = gui_env
    settings_path = backend.settings.path

    settings_path.write_text("{corrupted json", encoding="utf-8")
    window.navigate("settings")
    settings_view = window._views["settings"]

    assert "Warning:" in settings_view.corruption_banner.kwargs["text"]
    assert settings_path.read_text(encoding="utf-8") == "{corrupted json"

    settings_view.interval_entry.delete(0, "end")
    settings_view.interval_entry.insert(0, "invalid")
    settings_view.save_settings()
    assert "whole number" in settings_view.feedback_label.kwargs["text"]
    assert settings_path.read_text(encoding="utf-8") == "{corrupted json"

    settings_view.interval_entry.delete(0, "end")
    settings_view.interval_entry.insert(0, "60")
    settings_view.theme_var.set(ThemeMode.LIGHT.value)
    settings_view.save_settings()
    assert "saved successfully" in settings_view.feedback_label.kwargs["text"]
    assert fake_ctk.appearance_modes[-1] == "light"
    assert backend.settings.load().default_interval_seconds == 60


def test_monitoring_event_polling_periodic_refresh_and_safe_shutdown(gui_env):
    _, _, _, backend, window = gui_env
    device = backend.devices.add_device(name="Edge", address="192.0.2.10", interval_seconds=5)
    assert device.id is not None

    dash = window._views["dashboard"]
    dash._handle_start_all()
    assert backend.monitoring.is_monitoring(device.id) is True
    assert "Active" in window.sidebar_monitor_label.kwargs["text"]

    window._poll_monitoring_events()
    window._periodic_refresh()
    assert window._event_poll_job is not None
    assert window._refresh_job is not None

    window.on_close()
    assert window.is_closing is True
    assert window._event_poll_job is None
    assert window._refresh_job is None
    assert window._after_jobs == {}
    assert backend.is_closed is True
    assert window.winfo_exists() is False

    # Post-close callback invocation must be a safe no-op
    window._poll_monitoring_events()
    window._periodic_refresh()


def test_main_entry_point_launches_injected_gui_and_shuts_down(isolated_data_dir):
    called_with: list[NetPulseApplication] = []

    def _fake_launcher(app: NetPulseApplication) -> int:
        called_with.append(app)
        assert app.is_closed is False
        return 0

    rc = main([], launch_gui=_fake_launcher)
    assert rc == 0
    assert len(called_with) == 1
    assert called_with[0].is_closed is True


def test_main_no_gui_flag_exits_cleanly(isolated_data_dir):
    assert main(["--no-gui"]) == 0
