"""Dedicated Analytics view with date filtering, KPIs, Matplotlib charts, and CSV export."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from netpulse.application import (
    DEFAULT_MAX_CHART_POINTS,
    DeviceAnalyticsReport,
    ExportResult,
    NetPulseApplication,
)
from netpulse.core.errors import NetPulseError
from netpulse.core.models import Device
from netpulse.gui.controllers import BackgroundExportRunner, LatestTaskRunner, TaskOutcome
from netpulse.gui.formatters import (
    TIME_RANGE_CUSTOM,
    TIME_RANGE_LAST_24H,
    TIME_RANGE_PRESETS,
    format_availability,
    format_default_export_filename,
    format_device_choice,
    format_latency,
    format_latency_breakdown,
    format_packet_loss,
    resolve_time_range,
)
from netpulse.gui.theme import (
    FONT_BODY,
    FONT_SMALL,
    FONT_SUBTITLE,
    FONT_TITLE,
    PALETTE,
)
from netpulse.gui.views.base_view import BaseView
from netpulse.gui.widgets import AnalyticsChartWidget, MetricCard

POLL_INTERVAL_MS = 100
ALL_ACTIVE_DEVICES_LABEL = "All Active Devices"
NO_DEVICES_LABEL = "No devices available"


class AnalyticsView(BaseView):
    """Historical analytics, time-series visualization, and CSV export."""

    def __init__(
        self,
        master: object,
        app: NetPulseApplication,
        *,
        analytics_runner: LatestTaskRunner[DeviceAnalyticsReport] | None = None,
        export_runner: BackgroundExportRunner | None = None,
        save_dialog_fn: Callable[..., str] | None = None,
        confirm_overwrite_fn: Callable[[str, str], bool] | None = None,
        max_chart_points: int = DEFAULT_MAX_CHART_POINTS,
    ) -> None:
        super().__init__(master, app)
        self._analytics_runner = (
            analytics_runner
            if analytics_runner is not None
            else LatestTaskRunner[DeviceAnalyticsReport](name_prefix="netpulse-analytics")
        )
        self._export_runner = (
            export_runner if export_runner is not None else BackgroundExportRunner()
        )
        self._save_dialog_fn = save_dialog_fn or filedialog.asksaveasfilename
        self._confirm_overwrite_fn = confirm_overwrite_fn or messagebox.askyesno
        self._max_chart_points = max_chart_points

        self._choice_to_device: dict[str, Device | None] = {}
        self._analytics_poll_job: str | None = None
        self._export_poll_job: str | None = None
        self._active_analytics_request_id: int | None = None
        self._active_export_request_id: int | None = None
        self._pending_export_context: dict[str, object] | None = None
        self._last_report: DeviceAnalyticsReport | None = None

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(4, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=24, pady=(20, 10))
        header.grid_columnconfigure(0, weight=1)

        title_box = ctk.CTkFrame(header, fg_color="transparent")
        title_box.grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            title_box,
            text="Analytics & Export",
            font=FONT_TITLE,
            text_color=PALETTE.text_primary,
            anchor="w",
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            title_box,
            text="Historical availability, latency, packet loss trends, and CSV export",
            font=FONT_SUBTITLE,
            text_color=PALETTE.text_secondary,
            anchor="w",
        ).grid(row=1, column=0, sticky="w")

        actions = ctk.CTkFrame(header, fg_color="transparent")
        actions.grid(row=0, column=1, sticky="e")

        self.export_btn = ctk.CTkButton(
            actions,
            text="Export CSV",
            width=115,
            fg_color=PALETTE.accent,
            hover_color=PALETTE.accent_hover,
            command=self.prompt_export_csv,
        )
        self.export_btn.grid(row=0, column=0, padx=(0, 8))

        self.refresh_btn = ctk.CTkButton(
            actions,
            text="Refresh",
            width=90,
            fg_color=PALETTE.neutral_btn,
            hover_color=PALETTE.neutral_btn_hover,
            text_color=PALETTE.text_primary,
            command=self.refresh_data,
        )
        self.refresh_btn.grid(row=0, column=1)

        # Primary filter bar
        filters = ctk.CTkFrame(self, fg_color="transparent")
        filters.grid(row=1, column=0, sticky="ew", padx=24, pady=(0, 8))

        ctk.CTkLabel(filters, text="Scope:", font=FONT_BODY).grid(row=0, column=0, padx=(0, 8))
        self.device_var = ctk.StringVar(value=NO_DEVICES_LABEL)
        self.device_menu = ctk.CTkOptionMenu(
            filters,
            variable=self.device_var,
            values=[NO_DEVICES_LABEL],
            width=280,
            command=lambda _choice: self.request_analytics_refresh(),
        )
        self.device_menu.grid(row=0, column=1, padx=(0, 16))

        ctk.CTkLabel(filters, text="Range:", font=FONT_BODY).grid(row=0, column=2, padx=(0, 8))
        self.range_var = ctk.StringVar(value=TIME_RANGE_LAST_24H)
        self.range_menu = ctk.CTkOptionMenu(
            filters,
            variable=self.range_var,
            values=list(TIME_RANGE_PRESETS),
            width=145,
            command=self._on_range_changed,
        )
        self.range_menu.grid(row=0, column=3, padx=(0, 12))

        self.custom_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.custom_frame.grid(row=2, column=0, sticky="ew", padx=24, pady=(0, 8))

        ctk.CTkLabel(
            self.custom_frame,
            text="Start (YYYY-MM-DD):",
            font=FONT_SMALL,
            text_color=PALETTE.text_secondary,
        ).grid(row=0, column=0, padx=(0, 6))
        self.start_date_entry = ctk.CTkEntry(
            self.custom_frame,
            width=120,
            placeholder_text="2026-01-01",
            font=FONT_BODY,
        )
        self.start_date_entry.grid(row=0, column=1, padx=(0, 14))

        ctk.CTkLabel(
            self.custom_frame,
            text="End (YYYY-MM-DD):",
            font=FONT_SMALL,
            text_color=PALETTE.text_secondary,
        ).grid(row=0, column=2, padx=(0, 6))
        self.end_date_entry = ctk.CTkEntry(
            self.custom_frame,
            width=120,
            placeholder_text="2026-01-31",
            font=FONT_BODY,
        )
        self.end_date_entry.grid(row=0, column=3, padx=(0, 12))

        self.apply_custom_btn = ctk.CTkButton(
            self.custom_frame,
            text="Apply Dates",
            width=105,
            fg_color=PALETTE.neutral_btn,
            hover_color=PALETTE.neutral_btn_hover,
            text_color=PALETTE.text_primary,
            command=self.request_analytics_refresh,
        )
        self.apply_custom_btn.grid(row=0, column=4)
        self.custom_frame.grid_remove()

        # KPI cards
        cards = ctk.CTkFrame(self, fg_color="transparent")
        cards.grid(row=3, column=0, sticky="ew", padx=24, pady=(0, 12))
        for col in range(4):
            cards.grid_columnconfigure(col, weight=1, uniform="analytics_kpi")

        self.card_availability = MetricCard(
            cards, title="Availability", value="--", accent_color=PALETTE.accent
        )
        self.card_availability.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

        self.card_latency = MetricCard(
            cards, title="Avg Latency", value="--", accent_color=PALETTE.success
        )
        self.card_latency.grid(row=0, column=1, sticky="nsew", padx=8)

        self.card_packet_loss = MetricCard(
            cards, title="Avg Packet Loss", value="--", accent_color=PALETTE.warning
        )
        self.card_packet_loss.grid(row=0, column=2, sticky="nsew", padx=8)

        self.card_checks = MetricCard(cards, title="Total Checks", value="0")
        self.card_checks.grid(row=0, column=3, sticky="nsew", padx=(8, 0))

        # Chart panel
        self.chart = AnalyticsChartWidget(self, height=340)
        self.chart.grid(row=4, column=0, sticky="nsew", padx=24, pady=(0, 8))

        self.feedback_label = ctk.CTkLabel(
            self,
            text="",
            font=FONT_BODY,
            text_color=PALETTE.text_secondary,
            anchor="w",
        )
        self.feedback_label.grid(row=5, column=0, sticky="ew", padx=24, pady=(0, 14))

    def _on_range_changed(self, selected: str) -> None:
        if not self.is_alive():
            return
        if selected == TIME_RANGE_CUSTOM:
            self.custom_frame.grid(row=2, column=0, sticky="ew", padx=24, pady=(0, 8))
            self.feedback_label.configure(
                text="Enter YYYY-MM-DD start/end dates and click Apply Dates.",
                text_color=PALETTE.text_secondary,
            )
            return
        self.custom_frame.grid_remove()
        self.request_analytics_refresh()

    def refresh_data(self) -> None:
        """Reload available devices (including archived) and refresh analytics."""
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

        if devices:
            self._choice_to_device[ALL_ACTIVE_DEVICES_LABEL] = None
            choices.append(ALL_ACTIVE_DEVICES_LABEL)

        for device in devices:
            label = format_device_choice(device)
            if label in self._choice_to_device and device.id is not None:
                label = f"{label} #{device.id}"
            self._choice_to_device[label] = device
            choices.append(label)

        if not choices:
            self._analytics_runner.cancel_pending()
            self._active_analytics_request_id = None
            self.device_menu.configure(values=[NO_DEVICES_LABEL])
            self.device_var.set(NO_DEVICES_LABEL)
            self._reset_cards()
            self.chart.clear("Add a device and run monitoring to view analytics.")
            self.feedback_label.configure(
                text="No devices available for analytics.",
                text_color=PALETTE.text_secondary,
            )
            return

        self.device_menu.configure(values=choices)
        if previous in self._choice_to_device:
            self.device_var.set(previous)
        else:
            self.device_var.set(choices[0])

        self.request_analytics_refresh()

    def request_analytics_refresh(self) -> int | None:
        """Cancel any older analytics computation and launch a new background query."""
        if not self.is_alive():
            return None

        choice = self.device_var.get()
        if choice not in self._choice_to_device:
            self._reset_cards()
            self.chart.clear("Select a device to load analytics.")
            return None

        try:
            since, until = resolve_time_range(
                self.range_var.get(),
                start_date_text=self.start_date_entry.get(),
                end_date_text=self.end_date_entry.get(),
            )
        except NetPulseError as exc:
            self._analytics_runner.cancel_pending()
            self._active_analytics_request_id = None
            self.feedback_label.configure(text=str(exc), text_color=PALETTE.danger)
            return None

        selected_device = self._choice_to_device[choice]
        device_id = selected_device.id if selected_device is not None else None
        max_points = self._max_chart_points

        def _compute(cancel_event) -> DeviceAnalyticsReport:
            if cancel_event.is_set() or self._app.is_closed:
                raise NetPulseError("Analytics request cancelled.")
            if device_id is None:
                return self._app.analytics.get_overall_analytics(
                    include_archived=False,
                    since=since,
                    until=until,
                    max_points=max_points,
                )
            return self._app.analytics.get_device_analytics(
                device_id,
                since=since,
                until=until,
                max_points=max_points,
            )

        request_id = self._analytics_runner.submit(_compute)
        if request_id is None:
            return None

        self._active_analytics_request_id = request_id
        self.feedback_label.configure(
            text="Calculating analytics...",
            text_color=PALETTE.text_secondary,
        )
        self._schedule_analytics_poll()
        return request_id

    def _schedule_analytics_poll(self) -> None:
        if not self.is_alive():
            return
        self._cancel_analytics_poll()
        self._analytics_poll_job = self.after(POLL_INTERVAL_MS, self._poll_analytics_worker)

    def _cancel_analytics_poll(self) -> None:
        if self._analytics_poll_job is not None:
            try:
                self.after_cancel(self._analytics_poll_job)
            except Exception:
                pass
            self._analytics_poll_job = None

    def _poll_analytics_worker(self) -> None:
        self._cancel_analytics_poll()
        if not self.is_alive():
            return

        outcome = self._analytics_runner.poll_latest()
        if outcome is not None:
            self.apply_analytics_outcome(outcome)
            return

        if self._analytics_runner.is_running:
            self._schedule_analytics_poll()

    def apply_analytics_outcome(self, outcome: TaskOutcome[DeviceAnalyticsReport]) -> bool:
        """Render a background analytics outcome only if view is alive and request is current."""
        if not self.is_alive():
            return False
        if (
            outcome.cancelled
            or self._active_analytics_request_id is None
            or outcome.request_id != self._active_analytics_request_id
            or not self._analytics_runner.is_current(outcome.request_id)
        ):
            return False

        if outcome.error is not None:
            self.feedback_label.configure(
                text=f"Analytics failed: {outcome.error}",
                text_color=PALETTE.danger,
            )
            return True

        if outcome.result is None:
            return False

        self.render_report(outcome.result)
        return True

    def render_report(self, report: DeviceAnalyticsReport) -> None:
        """Update KPI cards, Matplotlib chart, and status text from ``report``."""
        if not self.is_alive():
            return
        self._last_report = report
        summary = report.summary

        avail_sub = (
            f"{summary.online_checks + summary.degraded_checks} of "
            f"{summary.known_status_checks} known check(s)"
            if summary.known_status_checks > 0
            else "No checks with known status"
        )
        self.card_availability.set_metric(
            format_availability(summary.availability_percent),
            subtitle=avail_sub,
        )

        self.card_latency.set_metric(
            format_latency(summary.avg_latency_ms),
            subtitle=format_latency_breakdown(
                summary.min_latency_ms,
                summary.max_latency_ms,
                summary.p95_latency_ms,
            ),
        )

        loss_sub = (
            f"Min {format_packet_loss(summary.min_packet_loss_percent)} | "
            f"Max {format_packet_loss(summary.max_packet_loss_percent)}"
            if summary.packet_loss_sample_count > 0
            else "No packet loss samples"
        )
        self.card_packet_loss.set_metric(
            format_packet_loss(summary.avg_packet_loss_percent),
            subtitle=loss_sub,
        )

        self.card_checks.set_metric(
            str(summary.total_checks),
            subtitle=(
                f"{summary.online_checks} online, {summary.degraded_checks} degraded, "
                f"{summary.offline_checks} offline"
            ),
        )

        self.chart.render_report(report)

        scope_name = report.device.name if report.device is not None else ALL_ACTIVE_DEVICES_LABEL
        if report.raw_point_count == 0:
            msg = f"No monitoring records found for {scope_name} in the selected range."
        elif report.is_downsampled:
            msg = (
                f"Loaded {report.raw_point_count} record(s) for {scope_name} "
                f"(chart downsampled to {report.displayed_point_count} points)."
            )
        else:
            msg = f"Loaded {report.raw_point_count} record(s) for {scope_name}."
        self.feedback_label.configure(text=msg, text_color=PALETTE.text_secondary)

    def _reset_cards(self) -> None:
        self.card_availability.set_metric("--", subtitle="")
        self.card_latency.set_metric("--", subtitle="")
        self.card_packet_loss.set_metric("--", subtitle="")
        self.card_checks.set_metric("0", subtitle="")

    def prompt_export_csv(self) -> None:
        """Ask the user for a destination CSV file and launch a background export."""
        if not self.is_alive():
            return
        if self._export_runner.is_running:
            self.feedback_label.configure(
                text="A CSV export is already in progress.",
                text_color=PALETTE.warning,
            )
            return

        choice = self.device_var.get()
        if choice not in self._choice_to_device:
            self.feedback_label.configure(
                text="No device data available to export.",
                text_color=PALETTE.warning,
            )
            return

        try:
            since, until = resolve_time_range(
                self.range_var.get(),
                start_date_text=self.start_date_entry.get(),
                end_date_text=self.end_date_entry.get(),
            )
        except NetPulseError as exc:
            self.feedback_label.configure(text=str(exc), text_color=PALETTE.danger)
            return

        selected_device = self._choice_to_device[choice]
        suggested = format_default_export_filename(
            selected_device.name if selected_device is not None else "all_active_devices"
        )
        selected_path = self._save_dialog_fn(
            title="Export Monitoring History to CSV",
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

        self.start_export(
            target,
            device_id=selected_device.id if selected_device is not None else None,
            since=since,
            until=until,
            overwrite=overwrite,
        )

    def start_export(
        self,
        destination: Path,
        *,
        device_id: int | None,
        since=None,
        until=None,
        overwrite: bool = False,
    ) -> int | None:
        """Start a non-blocking CSV export via :class:`BackgroundExportRunner`."""
        if not self.is_alive():
            return None

        self._pending_export_context = {
            "destination": destination,
            "device_id": device_id,
            "since": since,
            "until": until,
        }

        def _work() -> ExportResult:
            if device_id is None:
                return self._app.export.export_all_history_csv(
                    destination,
                    include_archived=False,
                    since=since,
                    until=until,
                    overwrite=overwrite,
                )
            return self._app.export.export_device_history_csv(
                device_id,
                destination,
                since=since,
                until=until,
                overwrite=overwrite,
            )

        try:
            req_id = self._export_runner.start_export(_work)
        except NetPulseError as exc:
            self.feedback_label.configure(text=str(exc), text_color=PALETTE.danger)
            return None

        if req_id is None:
            return None

        self._active_export_request_id = req_id
        self.export_btn.configure(state="disabled", text="Exporting...")
        self.feedback_label.configure(
            text=f"Exporting CSV to {destination.name}...",
            text_color=PALETTE.text_secondary,
        )
        self._schedule_export_poll()
        return req_id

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
        """Render a completed background export outcome safely on the main thread."""
        if not self.is_alive():
            return False
        if outcome.cancelled:
            return False

        self.export_btn.configure(state="normal", text="Export CSV")

        if outcome.file_exists and self._pending_export_context is not None:
            ctx = self._pending_export_context
            dest = ctx["destination"]
            assert isinstance(dest, Path)
            confirmed = bool(
                self._confirm_overwrite_fn(
                    "Overwrite Existing File?",
                    f"The file '{dest.name}' already exists. Do you want to replace it?",
                )
            )
            if confirmed and self.is_alive():
                self.start_export(
                    dest,
                    device_id=ctx["device_id"],  # type: ignore[arg-type]
                    since=ctx["since"],
                    until=ctx["until"],
                    overwrite=True,
                )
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
        """Cancel timers, shut down background runners, and release chart resources."""
        super().cleanup()
        self._active_analytics_request_id = None
        self._active_export_request_id = None
        self._cancel_analytics_poll()
        self._cancel_export_poll()
        self._analytics_runner.shutdown()
        self._export_runner.shutdown()
        self.chart.cleanup()
