"""Reusable color-coded status badge widget."""

from __future__ import annotations

import customtkinter as ctk

from netpulse.core.models import DeviceStatus
from netpulse.gui.formatters import format_status_label
from netpulse.gui.theme import FONT_SMALL, STATUS_COLORS


class StatusBadge(ctk.CTkLabel):
    """Compact pill badge showing ONLINE / DEGRADED / OFFLINE / UNKNOWN."""

    def __init__(
        self,
        master: object,
        *,
        status: DeviceStatus = DeviceStatus.UNKNOWN,
        text: str | None = None,
        width: int = 88,
    ) -> None:
        super().__init__(
            master,
            text=text if text is not None else format_status_label(status),
            width=width,
            height=24,
            corner_radius=12,
            font=(FONT_SMALL[0], FONT_SMALL[1], "bold"),
            text_color="#FFFFFF",
            fg_color=STATUS_COLORS.get(status, STATUS_COLORS[DeviceStatus.UNKNOWN]),
        )
        self._status = status

    def set_status(self, status: DeviceStatus, *, text: str | None = None) -> None:
        """Update the badge color and label."""
        self._status = status
        color = STATUS_COLORS.get(status, STATUS_COLORS[DeviceStatus.UNKNOWN])
        self.configure(
            text=text if text is not None else format_status_label(status),
            fg_color=color,
        )
