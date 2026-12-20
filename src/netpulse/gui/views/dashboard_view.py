"""Dashboard view displaying real-time and historical overview metrics."""

from __future__ import annotations

from collections.abc import Callable

import customtkinter as ctk

from netpulse.application import DashboardStats, NetPulseApplication
from netpulse.core.errors import NetPulseError
from netpulse.gui.formatters import (
    format_availability,
    format_history_row,
    format_status_label,
    format_status_source,
    format_timestamp,
)
from netpulse.gui.theme import (
    FONT_BODY,
    FONT_SECTION,
    FONT_SMALL,
    FONT_SUBTITLE,
    FONT_TITLE,
    PALETTE,
)
from netpulse.gui.views.base_view import BaseView
from netpulse.gui.widgets import DataTable, MetricCard, TableColumn


class DashboardView(BaseView):
    """Main overview dashboard powered by :class:`DashboardService`."""

    def __init__(
        self,
        master: object,
        app: NetPulseApplication,
        *,
        on_monitoring_changed: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(master, app)
        self._on_monitoring_changed = on_monitoring_changed

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        self.grid_rowconfigure(5, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=24, pady=(20, 12))
        header.grid_columnconfigure(0, weight=1)

        title_box = ctk.CTkFrame(header, fg_color="transparent")
        title_box.grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            title_box,
            text="Dashboard",
            font=FONT_TITLE,
            text_color=PALETTE.text_primary,
            anchor="w",
        ).grid(row=0, column=0, sticky="w")
        self.subtitle_label = ctk.CTkLabel(
            title_box,
            text="Live monitoring overview and recent network activity",
            font=FONT_SUBTITLE,
            text_color=PALETTE.text_secondary,
            anchor="w",
        )
        self.subtitle_label.grid(row=1, column=0, sticky="w")

        controls = ctk.CTkFrame(header, fg_color="transparent")
        controls.grid(row=0, column=1, sticky="e")

        self.monitoring_state_label = ctk.CTkLabel(
            controls,
            text="Monitoring: Idle",
            font=FONT_SMALL,
            text_color=PALETTE.text_secondary,
        )
        self.monitoring_state_label.grid(row=0, column=0, padx=(0, 12))

        self.start_btn = ctk.CTkButton(
            controls,
            text="Start Monitoring",
            width=135,
            fg_color=PALETTE.success,
            hover_color="#15803D",
            command=self._handle_start_all,
        )
        self.start_btn.grid(row=0, column=1, padx=4)

        self.stop_btn = ctk.CTkButton(
            controls,
            text="Stop Monitoring",
            width=135,
            fg_color=PALETTE.danger,
            hover_color=PALETTE.danger_hover,
            command=self._handle_stop_all,
        )
        self.stop_btn.grid(row=0, column=2, padx=4)

        self.refresh_btn = ctk.CTkButton(
            controls,
            text="Refresh",
            width=90,
            fg_color=PALETTE.neutral_btn,
            hover_color=PALETTE.neutral_btn_hover,
            text_color=PALETTE.text_primary,
            command=self.refresh_data,
        )
        self.refresh_btn.grid(row=0, column=3, padx=(4, 0))

        cards_frame = ctk.CTkFrame(self, fg_color="transparent")
        cards_frame.grid(row=1, column=0, sticky="ew", padx=24, pady=(0, 14))
        for col in range(5):
            cards_frame.grid_columnconfigure(col, weight=1, uniform="kpi")

        self.card_total = MetricCard(cards_frame, title="Active Devices", value="0")
        self.card_total.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

        self.card_online = MetricCard(
            cards_frame, title="Online", value="0", accent_color=PALETTE.success
        )
        self.card_online.grid(row=0, column=1, sticky="nsew", padx=8)

        self.card_degraded = MetricCard(
            cards_frame, title="Degraded", value="0", accent_color=PALETTE.warning
        )
        self.card_degraded.grid(row=0, column=2, sticky="nsew", padx=8)

        self.card_offline = MetricCard(
            cards_frame, title="Offline", value="0", accent_color=PALETTE.danger
        )
        self.card_offline.grid(row=0, column=3, sticky="nsew", padx=8)

        self.card_availability = MetricCard(
            cards_frame, title="Availability", value="--", accent_color=PALETTE.accent
        )
        self.card_availability.grid(row=0, column=4, sticky="nsew", padx=(8, 0))

        ctk.CTkLabel(
            self,
            text="Device Status Overview",
            font=FONT_SECTION,
            text_color=PALETTE.text_primary,
            anchor="w",
        ).grid(row=2, column=0, sticky="w", padx=24, pady=(4, 6))

        self.overview_table = DataTable(
            self,
            columns=(
                TableColumn("Device", weight=2),
                TableColumn("Address", weight=2),
                TableColumn("Monitoring", weight=1),
                TableColumn("Status", weight=1, is_status=True),
                TableColumn("Source", weight=1),
                TableColumn("Last Check", weight=2),
            ),
            empty_message="No active devices yet. Add a device on the Devices page.",
            height=180,
        )
        self.overview_table.grid(row=3, column=0, sticky="nsew", padx=24, pady=(0, 12))

        ctk.CTkLabel(
            self,
            text="Recent Monitoring Activity",
            font=FONT_SECTION,
            text_color=PALETTE.text_primary,
            anchor="w",
        ).grid(row=4, column=0, sticky="w", padx=24, pady=(4, 6))

        self.activity_table = DataTable(
            self,
            columns=(
                TableColumn("Device", weight=2),
                TableColumn("Timestamp", weight=2),
                TableColumn("Status", weight=1, is_status=True),
                TableColumn("Latency", weight=1),
                TableColumn("Packet Loss", weight=1),
                TableColumn("Details", weight=2),
            ),
            empty_message="No monitoring checks recorded yet.",
            height=180,
        )
        self.activity_table.grid(row=5, column=0, sticky="nsew", padx=24, pady=(0, 12))

        self.feedback_label = ctk.CTkLabel(
            self,
            text="",
            font=FONT_BODY,
            text_color=PALETTE.danger,
            anchor="w",
        )
        self.feedback_label.grid(row=6, column=0, sticky="ew", padx=24, pady=(0, 12))

    def refresh_data(self) -> None:
        """Fetch latest statistics from :class:`DashboardService` and render."""
        if self._app.is_closed:
            return
        try:
            stats = self._app.dashboard.get_dashboard_stats(recent_limit=15)
        except NetPulseError as exc:
            self.feedback_label.configure(text=f"Failed to load dashboard: {exc}")
            return
        self.feedback_label.configure(text="")
        self.render_stats(stats)

    def render_stats(self, stats: DashboardStats) -> None:
        """Render a :class:`DashboardStats` snapshot onto cards and tables."""
        self.card_total.set_metric(
            str(stats.total_active_devices),
            subtitle=f"{stats.enabled_devices} enabled, {stats.disabled_devices} disabled",
        )
        self.card_online.set_metric(
            str(stats.online_devices),
            subtitle=f"{stats.currently_monitored_devices} actively monitored",
        )
        self.card_degraded.set_metric(
            str(stats.degraded_devices),
            subtitle=f"{stats.unknown_devices} unknown status",
        )
        self.card_offline.set_metric(
            str(stats.offline_devices),
            subtitle=f"{stats.devices_without_history} without history",
        )
        avail_sub = (
            f"Based on {stats.devices_with_known_status} device(s) with known status"
            if stats.devices_with_known_status > 0
            else "No devices with known status"
        )
        self.card_availability.set_metric(
            format_availability(stats.availability_percent),
            subtitle=avail_sub,
        )

        if stats.currently_monitored_devices > 0:
            self.monitoring_state_label.configure(
                text=f"Monitoring: Active ({stats.currently_monitored_devices} device(s))",
                text_color=PALETTE.success,
            )
        else:
            self.monitoring_state_label.configure(
                text="Monitoring: Idle",
                text_color=PALETTE.text_secondary,
            )

        name_by_id = {
            ov.device.id: ov.device.name
            for ov in stats.device_overviews
            if ov.device.id is not None
        }
        overview_rows = [
            (
                ov.device.id,
                (
                    ov.device.name,
                    ov.device.address,
                    "Running" if ov.is_monitored else "Idle",
                    format_status_label(ov.current_status),
                    format_status_source(ov.status_source),
                    format_timestamp(ov.last_checked_at),
                ),
            )
            for ov in stats.device_overviews
        ]
        self.overview_table.set_rows(overview_rows, preserve_selection=False)

        activity_rows = [
            (
                res.id or idx,
                format_history_row(res, name_by_id.get(res.device_id, f"Device #{res.device_id}")),
            )
            for idx, res in enumerate(stats.recent_activity)
        ]
        self.activity_table.set_rows(activity_rows, preserve_selection=False)

    def _handle_start_all(self) -> None:
        if self._app.is_closed:
            return
        try:
            started = self._app.monitoring.start_all()
        except NetPulseError as exc:
            self.feedback_label.configure(text=str(exc), text_color=PALETTE.danger)
            return
        if started:
            self.feedback_label.configure(
                text=f"Started monitoring {len(started)} device(s).",
                text_color=PALETTE.success,
            )
        else:
            self.feedback_label.configure(
                text="No additional enabled devices to start.",
                text_color=PALETTE.text_secondary,
            )
        self.refresh_data()
        if self._on_monitoring_changed is not None:
            self._on_monitoring_changed()

    def _handle_stop_all(self) -> None:
        if self._app.is_closed:
            return
        try:
            self._app.monitoring.stop_all()
        except NetPulseError as exc:
            self.feedback_label.configure(text=str(exc), text_color=PALETTE.danger)
            return
        self.feedback_label.configure(
            text="Stopped all background monitoring.",
            text_color=PALETTE.text_secondary,
        )
        self.refresh_data()
        if self._on_monitoring_changed is not None:
            self._on_monitoring_changed()
