"""Device management and per-device monitoring controls view."""

from __future__ import annotations

from collections.abc import Callable

import customtkinter as ctk

from netpulse.application import NetPulseApplication
from netpulse.core.errors import NetPulseError
from netpulse.core.models import Device
from netpulse.gui.dialogs import ConfirmArchiveDialog, DeviceDialog
from netpulse.gui.formatters import DeviceFormData, format_status_label
from netpulse.gui.theme import (
    FONT_BODY,
    FONT_SUBTITLE,
    FONT_TITLE,
    PALETTE,
)
from netpulse.gui.views.base_view import BaseView
from netpulse.gui.widgets import DataTable, TableColumn


class DevicesView(BaseView):
    """CRUD, enable/disable, archival, and monitoring controls for devices."""

    def __init__(
        self,
        master: object,
        app: NetPulseApplication,
        *,
        on_monitoring_changed: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(master, app)
        self._on_monitoring_changed = on_monitoring_changed
        self._devices_by_id: dict[int, Device] = {}

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=24, pady=(20, 10))
        header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header,
            text="Devices",
            font=FONT_TITLE,
            text_color=PALETTE.text_primary,
            anchor="w",
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            header,
            text="Manage monitored network targets and control per-device workers",
            font=FONT_SUBTITLE,
            text_color=PALETTE.text_secondary,
            anchor="w",
        ).grid(row=1, column=0, sticky="w")

        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.grid(row=1, column=0, sticky="ew", padx=24, pady=(0, 12))

        self.add_btn = ctk.CTkButton(
            toolbar,
            text="+ Add Device",
            width=120,
            fg_color=PALETTE.accent,
            hover_color=PALETTE.accent_hover,
            command=self.open_add_dialog,
        )
        self.add_btn.grid(row=0, column=0, padx=(0, 6), pady=2)

        self.edit_btn = ctk.CTkButton(
            toolbar,
            text="Edit",
            width=80,
            fg_color=PALETTE.neutral_btn,
            hover_color=PALETTE.neutral_btn_hover,
            text_color=PALETTE.text_primary,
            command=self.open_edit_dialog,
        )
        self.edit_btn.grid(row=0, column=1, padx=4, pady=2)

        self.enable_btn = ctk.CTkButton(
            toolbar,
            text="Enable",
            width=82,
            fg_color=PALETTE.neutral_btn,
            hover_color=PALETTE.neutral_btn_hover,
            text_color=PALETTE.text_primary,
            command=self.enable_selected,
        )
        self.enable_btn.grid(row=0, column=2, padx=4, pady=2)

        self.disable_btn = ctk.CTkButton(
            toolbar,
            text="Disable",
            width=82,
            fg_color=PALETTE.neutral_btn,
            hover_color=PALETTE.neutral_btn_hover,
            text_color=PALETTE.text_primary,
            command=self.disable_selected,
        )
        self.disable_btn.grid(row=0, column=3, padx=4, pady=2)

        self.archive_btn = ctk.CTkButton(
            toolbar,
            text="Archive",
            width=84,
            fg_color=PALETTE.danger,
            hover_color=PALETTE.danger_hover,
            command=self.open_archive_dialog,
        )
        self.archive_btn.grid(row=0, column=4, padx=4, pady=2)

        self.start_selected_btn = ctk.CTkButton(
            toolbar,
            text="Start Monitor",
            width=112,
            fg_color=PALETTE.success,
            hover_color="#15803D",
            command=self.start_selected_monitoring,
        )
        self.start_selected_btn.grid(row=0, column=5, padx=(14, 4), pady=2)

        self.stop_selected_btn = ctk.CTkButton(
            toolbar,
            text="Stop Monitor",
            width=112,
            fg_color=PALETTE.warning,
            hover_color="#B45309",
            command=self.stop_selected_monitoring,
        )
        self.stop_selected_btn.grid(row=0, column=6, padx=4, pady=2)

        self.refresh_btn = ctk.CTkButton(
            toolbar,
            text="Refresh",
            width=84,
            fg_color=PALETTE.neutral_btn,
            hover_color=PALETTE.neutral_btn_hover,
            text_color=PALETTE.text_primary,
            command=self.refresh_data,
        )
        self.refresh_btn.grid(row=0, column=7, padx=(14, 0), pady=2)

        self.table = DataTable(
            self,
            columns=(
                TableColumn("Name", weight=2),
                TableColumn("Address", weight=2),
                TableColumn("Interval", weight=1),
                TableColumn("Enabled", weight=1),
                TableColumn("Monitoring", weight=1),
                TableColumn("Status", weight=1, is_status=True),
            ),
            empty_message="No active devices configured. Click '+ Add Device' to begin.",
            selectable=True,
            height=420,
        )
        self.table.grid(row=2, column=0, sticky="nsew", padx=24, pady=(0, 10))

        self.feedback_label = ctk.CTkLabel(
            self,
            text="",
            font=FONT_BODY,
            text_color=PALETTE.text_secondary,
            anchor="w",
        )
        self.feedback_label.grid(row=3, column=0, sticky="ew", padx=24, pady=(0, 14))

    def refresh_data(self) -> None:
        """Reload active devices and their monitoring statuses."""
        if self._app.is_closed:
            return
        try:
            stats = self._app.dashboard.get_dashboard_stats(recent_limit=0)
        except NetPulseError as exc:
            self._set_feedback(f"Failed to load devices: {exc}", is_error=True)
            return

        self._devices_by_id = {
            ov.device.id: ov.device for ov in stats.device_overviews if ov.device.id is not None
        }
        rows = [
            (
                ov.device.id,
                (
                    ov.device.name,
                    ov.device.address,
                    f"{ov.device.interval_seconds}s",
                    "Yes" if ov.device.enabled else "No",
                    "Running" if ov.is_monitored else "Idle",
                    format_status_label(ov.current_status),
                ),
            )
            for ov in stats.device_overviews
        ]
        self.table.set_rows(rows, preserve_selection=True)

    def _selected_device(self) -> Device | None:
        key = self.table.selected_key
        if key is None:
            self._set_feedback("Select a device from the list first.", is_error=True)
            return None
        device = self._devices_by_id.get(key)
        if device is None:
            self._set_feedback("Selected device is no longer active.", is_error=True)
            return None
        return device

    def open_add_dialog(self) -> None:
        default_interval = self._app.settings.get().default_interval_seconds
        DeviceDialog(
            self,
            on_submit=self.submit_add_device,
            default_interval_seconds=default_interval,
        )

    def submit_add_device(self, form: DeviceFormData) -> Device:
        created = self._app.devices.add_device(
            name=form.name,
            address=form.address,
            interval_seconds=form.interval_seconds,
            enabled=form.enabled,
        )
        self._set_feedback(f"Added device '{created.name}'.", is_error=False)
        self.refresh_data()
        return created

    def open_edit_dialog(self) -> None:
        device = self._selected_device()
        if device is None or device.id is None:
            return
        device_id = device.id
        DeviceDialog(
            self,
            device=device,
            on_submit=lambda form: self.submit_edit_device(device_id, form),
        )

    def submit_edit_device(self, device_id: int, form: DeviceFormData) -> Device:
        updated = self._app.devices.update_device(
            device_id,
            name=form.name,
            address=form.address,
            interval_seconds=form.interval_seconds,
            enabled=form.enabled,
        )
        self._set_feedback(f"Updated device '{updated.name}'.", is_error=False)
        self.refresh_data()
        if self._on_monitoring_changed is not None:
            self._on_monitoring_changed()
        return updated

    def enable_selected(self) -> None:
        device = self._selected_device()
        if device is None or device.id is None:
            return
        try:
            updated = self._app.devices.enable_device(device.id)
        except NetPulseError as exc:
            self._set_feedback(str(exc), is_error=True)
            return
        self._set_feedback(f"Enabled '{updated.name}'.", is_error=False)
        self.refresh_data()

    def disable_selected(self) -> None:
        device = self._selected_device()
        if device is None or device.id is None:
            return
        try:
            updated = self._app.devices.disable_device(device.id)
        except NetPulseError as exc:
            self._set_feedback(str(exc), is_error=True)
            return
        self._set_feedback(f"Disabled '{updated.name}'.", is_error=False)
        self.refresh_data()
        if self._on_monitoring_changed is not None:
            self._on_monitoring_changed()

    def open_archive_dialog(self) -> None:
        device = self._selected_device()
        if device is None or device.id is None:
            return
        device_id = device.id
        ConfirmArchiveDialog(
            self,
            device=device,
            on_confirm=lambda: self.archive_device(device_id, device.name),
        )

    def archive_device(self, device_id: int, device_name: str) -> None:
        try:
            self._app.devices.archive_device(device_id)
        except NetPulseError as exc:
            self._set_feedback(str(exc), is_error=True)
            return
        self._set_feedback(
            f"Archived '{device_name}'. Historical monitoring records were preserved.",
            is_error=False,
        )
        self.refresh_data()
        if self._on_monitoring_changed is not None:
            self._on_monitoring_changed()

    def start_selected_monitoring(self) -> None:
        device = self._selected_device()
        if device is None or device.id is None:
            return
        try:
            started = self._app.monitoring.start_device(device.id)
        except NetPulseError as exc:
            self._set_feedback(str(exc), is_error=True)
            return
        msg = (
            f"Started monitoring '{device.name}'."
            if started
            else f"'{device.name}' is already being monitored."
        )
        self._set_feedback(msg, is_error=False)
        self.refresh_data()
        if self._on_monitoring_changed is not None:
            self._on_monitoring_changed()

    def stop_selected_monitoring(self) -> None:
        device = self._selected_device()
        if device is None or device.id is None:
            return
        try:
            self._app.monitoring.stop_device(device.id)
        except NetPulseError as exc:
            self._set_feedback(str(exc), is_error=True)
            return
        self._set_feedback(f"Stopped monitoring '{device.name}'.", is_error=False)
        self.refresh_data()
        if self._on_monitoring_changed is not None:
            self._on_monitoring_changed()

    def _set_feedback(self, message: str, *, is_error: bool) -> None:
        color = PALETTE.danger if is_error else PALETTE.success
        self.feedback_label.configure(text=message, text_color=color)
