"""Base class for NetPulse GUI pages."""

from __future__ import annotations

import customtkinter as ctk

from netpulse.application import NetPulseApplication
from netpulse.gui.theme import PALETTE


class BaseView(ctk.CTkFrame):
    """Common base frame for full-page application views."""

    def __init__(self, master: object, app: NetPulseApplication) -> None:
        super().__init__(master, fg_color=PALETTE.bg_app, corner_radius=0)
        self._app = app
        self._is_active = False
        self._closed = False

    def is_alive(self) -> bool:
        """Return True only if the view, backend app, and underlying widget are active."""
        if self._closed or self._app.is_closed:
            return False
        try:
            return bool(self.winfo_exists())
        except Exception:
            return False

    def on_show(self) -> None:
        """Called when the view becomes the active page."""
        self._is_active = True
        self.refresh_data()

    def on_hide(self) -> None:
        """Called when navigating away from the view."""
        self._is_active = False

    def refresh_data(self) -> None:
        """Refresh displayed data from application services."""

    def cleanup(self) -> None:
        """Cancel any view-local scheduled callbacks before shutdown."""
        self._closed = True
