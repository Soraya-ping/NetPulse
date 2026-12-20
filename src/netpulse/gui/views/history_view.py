"""Monitoring history view powered by HistoryService (including archived devices)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from netpulse.application import ExportResult, NetPulseApplication
from netpulse.core.errors import NetPulseError
from netpulse.core.models import Device
from netpulse.gui.controllers import BackgroundExportRunner, TaskOutcome
from netpulse.gui.formatters import (
    format_default_export_filename,
    format_device_choice,
    format_history_row,
)
from netpulse.gui.theme import (
    FONT_BODY,
    FONT_SUBTITLE,
    FONT_TITLE,
    PALETTE,
)
from netpulse.gui.views.base_view import BaseView
from netpulse.gui.widgets import DataTable, TableColumn

LIMIT_CHOICES = ("25", "50", "100", "250")
NO_DEVICES_LABEL = "No devices available"
POLL_INTERVAL_MS = 100


class HistoryView(BaseView):
    """Inspect and export stored monitoring history for active and archived devices."""

    def __init__(
        self,
        master: object,
        app: NetPulseApplication,
        *,
        export_runner: BackgroundExportRunner | None = None,
        save_dialog_fn: Callable[..., str] | None = None,
        confirm_overwrite_fn: Callable[[str, str], bool] | None = None,
    ) -> None:
        super().__init__(master, app)
        self._choice_to_device: dict[str, Device] = {}
        self._export_runner = (
            export_runner if export_runner is not None else BackgroundExportRunner()
        )
        self._save_dialog_fn = save_dialog_fn or filedialog.asksaveasfilename
        self._confirm_overwrite_fn = confirm_overwrite_fn or messagebox.askyesno
        self._export_poll_job: str | None = None
        self._pending_export_context: dict[str, object] | None = None

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=24, pady=(20, 10))
        ctk.CTkLabel(
            header,
            text="Monitoring History",
            font=FONT_TITLE,
            text_color=PALETTE.text_primary,
            anchor="w",
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            header,
            text="Inspect historical monitoring records for active and archived devices",
            font=FONT_SUBTITLE,
            text_color=PALETTE.text_secondary,
            anchor="w",
        ).grid(row=1, column=0, sticky="w")

        filters = ctk.CTkFrame(self, fg_color="transparent")
        filters.grid(row=1, column=0, sticky="ew", padx=24, pady=(0, 12))

        ctk.CTkLabel(filters, text="Device:", font=FONT_BODY).grid(row=0, column=0, padx=(0, 8))
        self.device_var = ctk.StringVar(value=NO_DEVICES_LABEL)
        self.device_menu = ctk.CTkOptionMenu(
            filters,
            variable=self.device_var,
            values=[NO_DEVICES_LABEL],
            width=300,
            command=lambda _choice: self.load_selected_history(),
        )
        self.device_menu.grid(row=0, column=1, padx=(0, 16))

        ctk.CTkLabel(filters, text="Records:", font=FONT_BODY).grid(row=0, column=2, padx=(0, 8))
        self.limit_var = ctk.StringVar(value="50")
        self.limit_menu = ctk.CTkOptionMenu(
            filters,
            variable=self.limit_var,
            values=list(LIMIT_CHOICES),
            width=90,
            command=lambda _choice: self.load_selected_history(),
        )
        self.limit_menu.grid(row=0, column=3, padx=(0, 12))

        self.refresh_btn = ctk.CTkButton(
            filters,
            text="Refresh",
            width=90,
            fg_color=PALETTE.neutral_btn,
            hover_color=PALETTE.neutral_btn_hover,
            text_color=PALETTE.text_primary,
            command=self.refresh_data,
        )
        self.refresh_btn.grid(row=0, column=4, padx=(0, 8))

        self.export_btn = ctk.CTkButton(
            filters,
            text="Export CSV",
            width=105,
            fg_color=PALETTE.accent,
            hover_color=PALETTE.accent_hover,
            command=self.prompt_export_csv,
        )
        self.export_btn.grid(row=0, column=5)

        self.table = DataTable(
            self,
            columns=(
                TableColumn("Device", weight=2),
                TableColumn("Timestamp", weight=2),
                TableColumn("Status", weight=1, is_status=True),
                TableColumn("Latency", weight=1),
                TableColumn("Packet Loss", weight=1),
                TableColumn("Details", weight=2),
            ),
            empty_message="No monitoring history available for the selected device.",
            height=430,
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
        """Reload the device list (including archived) and active history rows."""
        if not self.is_alive():
            return
        try:
            devices = self._app.devices.list_devices(include_archived=True)
        except NetPulseError as exc:
            self.feedback_label.configure(
                text=f"Failed to load devices: {exc}",
                text_color=PALETTE.danger,
            )
            return

        previous = self.device_var.get()
        self._choice_to_device = {}
        choices: list[str] = []
        for device in devices:
            label = format_device_choice(device)
            if label in self._choice_to_device and device.id is not None:
                label = f"{label} #{device.id}"
            self._choice_to_device[label] = device
            choices.append(label)

        if not choices:
            self.device_menu.configure(values=[NO_DEVICES_LABEL])
            self.device_var.set(NO_DEVICES_LABEL)
            self.table.set_rows([], preserve_selection=False)
            self.feedback_label.configure(
                text="Add a device and run monitoring to view history.",
                text_color=PALETTE.text_secondary,
            )
            return

        self.device_menu.configure(values=choices)
        if previous in self._choice_to_device:
            self.device_var.set(previous)
        else:
            self.device_var.set(choices[0])

        self.load_selected_history()

    def load_selected_history(self) -> None:
        """Query :class:`HistoryService` for the currently selected device."""
        if not self.is_alive():
            return
        device = self._choice_to_device.get(self.device_var.get())
        if device is None or device.id is None:
            self.table.set_rows([], preserve_selection=False)
            return

        try:
            limit = int(self.limit_var.get())
            records = self._app.history.get_device_history(device.id, limit=limit)
        except (ValueError, NetPulseError) as exc:
            self.feedback_label.configure(text=str(exc), text_color=PALETTE.danger)
            return

        display_name = f"{device.name} [Archived]" if device.is_archived else device.name
        rows = [
            (rec.id or idx, format_history_row(rec, display_name))
            for idx, rec in enumerate(records)
        ]
        self.table.set_rows(rows, preserve_selection=False)
        self.feedback_label.configure(
            text=f"Showing {len(records)} record(s) for {display_name}.",
            text_color=PALETTE.text_secondary,
        )

    def prompt_export_csv(self) -> None:
        """Export the selected device's full history to CSV with overwrite protection."""
        if not self.is_alive():
            return
        device = self._choice_to_device.get(self.device_var.get())
        if device is None or device.id is None:
            self.feedback_label.configure(
                text="Select a device to export its history.",
                text_color=PALETTE.warning,
            )
            return

        suggested = format_default_export_filename(device.name)
        selected_path = self._save_dialog_fn(
            title="Export Device History to CSV",
            defaultextension=".csv",
            initialfile=suggested,
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        if not selected_path:
            return

        target = Path(selected_path)
        overwrite = False
        if target.exists():
            confirmed = bool(
                self._confirm_overwrite_fn(
                    "Overwrite Existing File?",
                    f"The file '{target.name}' already exists. Do you want to replace it?",
                )
            )
            if not confirmed:
                self.feedback_label.configure(
                    text="CSV export cancelled (existing file was not overwritten).",
                    text_color=PALETTE.text_secondary,
                )
                return
            overwrite = True

        self._start_export(target, device.id, overwrite=overwrite)

    def _start_export(self, target: Path, device_id: int, *, overwrite: bool) -> None:
        if not self.is_alive():
            return
        self._pending_export_context = {"destination": target, "device_id": device_id}

        def _work() -> ExportResult:
            return self._app.export.export_device_history_csv(
                device_id,
                target,
                overwrite=overwrite,
            )

        try:
            req_id = self._export_runner.start_export(_work)
        except NetPulseError as exc:
            self.feedback_label.configure(text=str(exc), text_color=PALETTE.danger)
            return
        if req_id is None:
            return

        self.export_btn.configure(state="disabled", text="Exporting...")
        self.feedback_label.configure(
            text=f"Exporting CSV to {target.name}...",
            text_color=PALETTE.text_secondary,
        )
        self._schedule_export_poll()

    def _schedule_export_poll(self) -> None:
        if not self.is_alive():
            return
        self._cancel_export_poll()
        self._export_poll_job = self.after(POLL_INTERVAL_MS, self._poll_export_worker)

    def _cancel_export_poll(self) -> None:
        if self._export_poll_job is not None:
            try:
                self.after_cancel(self._export_poll_job)
            except Exception:
                pass
            self._export_poll_job = None

    def _poll_export_worker(self) -> None:
        self._cancel_export_poll()
        if not self.is_alive():
            return
        outcomes = self._export_runner.poll_results()
        if outcomes:
            self.apply_export_outcome(outcomes[-1])
            return
        if self._export_runner.is_running:
            self._schedule_export_poll()

    def apply_export_outcome(self, outcome: TaskOutcome[ExportResult]) -> bool:
        """Render a completed export outcome safely on the main thread."""
        if not self.is_alive() or outcome.cancelled:
            return False

        self.export_btn.configure(state="normal", text="Export CSV")
        if outcome.file_exists and self._pending_export_context is not None:
            dest = self._pending_export_context["destination"]
            dev_id = self._pending_export_context["device_id"]
            assert isinstance(dest, Path) and isinstance(dev_id, int)
            if self._confirm_overwrite_fn(
                "Overwrite Existing File?",
                f"The file '{dest.name}' already exists. Do you want to replace it?",
            ):
                self._start_export(dest, dev_id, overwrite=True)
            else:
                self.feedback_label.configure(
                    text="CSV export cancelled (existing file was not overwritten).",
                    text_color=PALETTE.text_secondary,
                )
            return True

        if outcome.error is not None:
            self.feedback_label.configure(
                text=f"Export failed: {outcome.error}",
                text_color=PALETTE.danger,
            )
            return True

        if outcome.result is not None:
            res = outcome.result
            self.feedback_label.configure(
                text=f"Exported {res.row_count} row(s) to {res.path.name}.",
                text_color=PALETTE.success,
            )
            return True
        return False

    def cleanup(self) -> None:
        """Cancel export polling and shut down the export runner."""
        super().cleanup()
        self._cancel_export_poll()
        self._export_runner.shutdown()
