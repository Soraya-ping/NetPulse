"""Embedded Matplotlib chart widget for the NetPulse Analytics view."""

from __future__ import annotations

import logging
from typing import Any

import customtkinter as ctk
from matplotlib.dates import AutoDateFormatter, AutoDateLocator
from matplotlib.figure import Figure

from netpulse.application.analytics_service import DeviceAnalyticsReport
from netpulse.gui.theme import FONT_BODY, PALETTE

logger = logging.getLogger(__name__)


def _is_dark_mode() -> bool:
    getter = getattr(ctk, "get_appearance_mode", None)
    if callable(getter):
        try:
            return str(getter()).lower() == "dark"
        except Exception:
            return True
    return True


def _pick_color(pair: tuple[str, str], *, dark: bool) -> str:
    return pair[1] if dark else pair[0]


class AnalyticsChartWidget(ctk.CTkFrame):
    """Renders latency and packet-loss time-series charts using Matplotlib."""

    def __init__(self, master: object, *, height: int = 360) -> None:
        super().__init__(
            master,
            fg_color=PALETTE.bg_surface,
            border_color=PALETTE.border,
            border_width=1,
            corner_radius=10,
            height=height,
        )
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._figure: Figure = Figure(figsize=(8.0, 4.2), dpi=100)
        self._canvas: Any = None
        self._canvas_widget: Any = None
        self._fallback_label: ctk.CTkLabel | None = None
        self._last_report: DeviceAnalyticsReport | None = None
        self._last_empty_message: str = "Select a device to load analytics."
        self._closed = False

        self._init_canvas()
        self.clear(self._last_empty_message)

    def _init_canvas(self) -> None:
        try:
            from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

            # FigureCanvasTkAgg requires a real Tk master; in headless mocked tests
            # this gracefully falls back to a text status label.
            if not hasattr(self, "tk"):
                raise RuntimeError("Headless or mocked Tk widget; skipping TkAgg canvas")

            canvas = FigureCanvasTkAgg(self._figure, master=self)
            widget = canvas.get_tk_widget()
            widget.grid(row=0, column=0, sticky="nsew", padx=8, pady=8)
            self._canvas = canvas
            self._canvas_widget = widget
        except Exception:
            logger.debug("Using fallback label for AnalyticsChartWidget", exc_info=True)
            self._canvas = None
            self._canvas_widget = None
            self._fallback_label = ctk.CTkLabel(
                self,
                text="",
                font=FONT_BODY,
                text_color=PALETTE.text_secondary,
                anchor="center",
            )
            self._fallback_label.grid(row=0, column=0, sticky="nsew", padx=16, pady=16)

    def clear(self, message: str = "No monitoring data available.") -> None:
        """Clear the chart and display an informational empty-state message."""
        if self._closed:
            return
        self._last_report = None
        self._last_empty_message = message
        dark = _is_dark_mode()
        bg = _pick_color(PALETTE.bg_surface, dark=dark)
        fg = _pick_color(PALETTE.text_secondary, dark=dark)

        self._figure.clear()
        self._figure.set_facecolor(bg)
        ax = self._figure.add_subplot(111)
        ax.set_facecolor(bg)
        ax.axis("off")
        ax.text(
            0.5,
            0.5,
            message,
            ha="center",
            va="center",
            color=fg,
            fontsize=11,
            transform=ax.transAxes,
        )
        self._redraw(fallback_text=message)

    def render_report(self, report: DeviceAnalyticsReport) -> None:
        """Plot latency and packet loss time series from ``report``."""
        if self._closed:
            return
        self._last_report = report

        if not report.series:
            self.clear("No monitoring records found for the selected filter range.")
            return

        dark = _is_dark_mode()
        bg = _pick_color(PALETTE.bg_surface, dark=dark)
        axes_bg = _pick_color(PALETTE.bg_surface_alt, dark=dark)
        text_primary = _pick_color(PALETTE.text_primary, dark=dark)
        text_secondary = _pick_color(PALETTE.text_secondary, dark=dark)
        grid_color = _pick_color(PALETTE.border, dark=dark)
        accent = _pick_color(PALETTE.accent, dark=dark)
        warning = _pick_color(PALETTE.warning, dark=dark)
        danger = _pick_color(PALETTE.danger, dark=dark)

        self._figure.clear()
        self._figure.set_facecolor(bg)
        ax_lat = self._figure.add_subplot(211)
        ax_loss = self._figure.add_subplot(212, sharex=ax_lat)

        for ax in (ax_lat, ax_loss):
            ax.set_facecolor(axes_bg)
            ax.tick_params(colors=text_secondary, labelsize=8)
            ax.grid(True, color=grid_color, linestyle="--", linewidth=0.5, alpha=0.6)
            for spine in ax.spines.values():
                spine.set_color(grid_color)

        lat_x = [p.timestamp.astimezone() for p in report.series if p.latency_ms is not None]
        lat_y = [p.latency_ms for p in report.series if p.latency_ms is not None]

        if lat_x:
            marker = "o" if len(lat_x) <= 40 else None
            ax_lat.plot(
                lat_x,
                lat_y,
                color=accent,
                linewidth=1.8,
                marker=marker,
                markersize=3.5,
                label="Latency (ms)",
            )
            ax_lat.set_ylim(bottom=0)
        else:
            ax_lat.text(
                0.5,
                0.5,
                "No latency measurements in this range",
                ha="center",
                va="center",
                color=text_secondary,
                fontsize=9,
                transform=ax_lat.transAxes,
            )
        ax_lat.set_ylabel("Latency (ms)", color=text_primary, fontsize=9)
        title_suffix = (
            f" ({report.displayed_point_count} of {report.raw_point_count} pts, downsampled)"
            if report.is_downsampled
            else f" ({report.raw_point_count} pts)"
        )
        ax_lat.set_title(
            f"Latency & Packet Loss Over Time{title_suffix}",
            color=text_primary,
            fontsize=10,
            pad=8,
        )

        loss_x = [
            p.timestamp.astimezone() for p in report.series if p.packet_loss_percent is not None
        ]
        loss_y = [p.packet_loss_percent for p in report.series if p.packet_loss_percent is not None]
        if loss_x:
            marker = "o" if len(loss_x) <= 40 else None
            ax_loss.plot(
                loss_x,
                loss_y,
                color=warning,
                linewidth=1.6,
                marker=marker,
                markersize=3.0,
                label="Packet Loss (%)",
            )
            ax_loss.fill_between(loss_x, loss_y, 0, color=danger, alpha=0.14)
            ax_loss.set_ylim(0, 105)
        else:
            ax_loss.text(
                0.5,
                0.5,
                "No packet loss measurements in this range",
                ha="center",
                va="center",
                color=text_secondary,
                fontsize=9,
                transform=ax_loss.transAxes,
            )
        ax_loss.set_ylabel("Packet Loss (%)", color=text_primary, fontsize=9)

        locator = AutoDateLocator()
        ax_loss.xaxis.set_major_locator(locator)
        ax_loss.xaxis.set_major_formatter(AutoDateFormatter(locator))
        self._figure.autofmt_xdate(rotation=20, ha="right")
        self._figure.tight_layout(pad=1.2)

        summary_text = f"Chart rendered: {report.displayed_point_count} point(s)" + (
            " (downsampled)" if report.is_downsampled else ""
        )
        self._redraw(fallback_text=summary_text)

    def _redraw(self, *, fallback_text: str) -> None:
        if self._canvas is not None:
            try:
                self._canvas.draw_idle()
            except Exception:
                logger.debug("Matplotlib canvas draw skipped", exc_info=True)
        elif self._fallback_label is not None:
            self._fallback_label.configure(text=fallback_text)

    def cleanup(self) -> None:
        """Release Matplotlib figure resources safely on shutdown."""
        self._closed = True
        try:
            self._figure.clear()
        except Exception:
            pass
        if self._canvas_widget is not None:
            try:
                self._canvas_widget.destroy()
            except Exception:
                pass
            self._canvas_widget = None
        self._canvas = None
