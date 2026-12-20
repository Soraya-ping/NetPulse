"""Reusable KPI summary card widget for the dashboard."""

from __future__ import annotations

import customtkinter as ctk

from netpulse.gui.theme import (
    FONT_METRIC_LABEL,
    FONT_METRIC_VALUE,
    FONT_SMALL,
    PALETTE,
)


class MetricCard(ctk.CTkFrame):
    """Displays a single dashboard metric with title, large value, and subtitle."""

    def __init__(
        self,
        master: object,
        *,
        title: str,
        value: str = "--",
        subtitle: str = "",
        accent_color: tuple[str, str] | None = None,
    ) -> None:
        super().__init__(
            master,
            fg_color=PALETTE.bg_surface,
            border_color=PALETTE.border,
            border_width=1,
            corner_radius=10,
        )
        self.grid_columnconfigure(0, weight=1)

        self._title_label = ctk.CTkLabel(
            self,
            text=title,
            font=FONT_METRIC_LABEL,
            text_color=PALETTE.text_secondary,
            anchor="w",
        )
        self._title_label.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 2))

        self._value_label = ctk.CTkLabel(
            self,
            text=value,
            font=FONT_METRIC_VALUE,
            text_color=accent_color if accent_color is not None else PALETTE.text_primary,
            anchor="w",
        )
        self._value_label.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 2))

        self._subtitle_label = ctk.CTkLabel(
            self,
            text=subtitle,
            font=FONT_SMALL,
            text_color=PALETTE.text_muted,
            anchor="w",
        )
        self._subtitle_label.grid(row=2, column=0, sticky="ew", padx=14, pady=(0, 12))

    def set_metric(self, value: str, *, subtitle: str | None = None) -> None:
        """Update displayed metric value and optional subtitle."""
        self._value_label.configure(text=value)
        if subtitle is not None:
            self._subtitle_label.configure(text=subtitle)
