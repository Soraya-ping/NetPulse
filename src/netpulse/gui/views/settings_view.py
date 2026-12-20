"""Application settings view powered by SettingsService."""

from __future__ import annotations

from collections.abc import Callable

import customtkinter as ctk

from netpulse.application import AppSettings, NetPulseApplication, SettingsError, ThemeMode
from netpulse.core.errors import NetPulseError
from netpulse.gui.formatters import parse_settings_form
from netpulse.gui.theme import (
    FONT_BODY,
    FONT_BODY_BOLD,
    FONT_SUBTITLE,
    FONT_TITLE,
    PALETTE,
)
from netpulse.gui.views.base_view import BaseView


class SettingsView(BaseView):
    """Configure monitoring defaults, ping parameters, theme, and refresh rate."""

    def __init__(
        self,
        master: object,
        app: NetPulseApplication,
        *,
        on_settings_applied: Callable[[AppSettings], None] | None = None,
    ) -> None:
        super().__init__(master, app)
        self._on_settings_applied = on_settings_applied

        self.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=24, pady=(20, 12))
        ctk.CTkLabel(
            header,
            text="Settings",
            font=FONT_TITLE,
            text_color=PALETTE.text_primary,
            anchor="w",
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            header,
            text="Configure monitoring defaults, ping options, theme, and refresh interval",
            font=FONT_SUBTITLE,
            text_color=PALETTE.text_secondary,
            anchor="w",
        ).grid(row=1, column=0, sticky="w")

        self.corruption_banner = ctk.CTkLabel(
            self,
            text="",
            font=FONT_BODY_BOLD,
            text_color=PALETTE.warning,
            anchor="w",
            wraplength=760,
        )
        self.corruption_banner.grid(row=1, column=0, sticky="ew", padx=24, pady=(0, 8))

        card = ctk.CTkFrame(
            self,
            fg_color=PALETTE.bg_surface,
            border_color=PALETTE.border,
            border_width=1,
            corner_radius=10,
        )
        card.grid(row=2, column=0, sticky="ew", padx=24, pady=(0, 14))
        card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            card, text="Default Monitoring Interval (s)", font=FONT_BODY_BOLD, anchor="w"
        ).grid(row=0, column=0, sticky="w", padx=18, pady=(16, 8))
        self.interval_entry = ctk.CTkEntry(card, width=220)
        self.interval_entry.grid(row=0, column=1, sticky="w", padx=18, pady=(16, 8))

        ctk.CTkLabel(card, text="Ping Timeout (s)", font=FONT_BODY_BOLD, anchor="w").grid(
            row=1, column=0, sticky="w", padx=18, pady=8
        )
        self.timeout_entry = ctk.CTkEntry(card, width=220)
        self.timeout_entry.grid(row=1, column=1, sticky="w", padx=18, pady=8)

        ctk.CTkLabel(card, text="Ping Attempts", font=FONT_BODY_BOLD, anchor="w").grid(
            row=2, column=0, sticky="w", padx=18, pady=8
        )
        self.attempts_entry = ctk.CTkEntry(card, width=220)
        self.attempts_entry.grid(row=2, column=1, sticky="w", padx=18, pady=8)

        ctk.CTkLabel(card, text="Theme", font=FONT_BODY_BOLD, anchor="w").grid(
            row=3, column=0, sticky="w", padx=18, pady=8
        )
        self.theme_var = ctk.StringVar(value=ThemeMode.DARK.value)
        self.theme_menu = ctk.CTkOptionMenu(
            card,
            variable=self.theme_var,
            values=[ThemeMode.DARK.value, ThemeMode.LIGHT.value, ThemeMode.SYSTEM.value],
            width=220,
        )
        self.theme_menu.grid(row=3, column=1, sticky="w", padx=18, pady=8)

        ctk.CTkLabel(
            card, text="Dashboard Refresh Interval (s)", font=FONT_BODY_BOLD, anchor="w"
        ).grid(row=4, column=0, sticky="w", padx=18, pady=(8, 16))
        self.refresh_entry = ctk.CTkEntry(card, width=220)
        self.refresh_entry.grid(row=4, column=1, sticky="w", padx=18, pady=(8, 16))

        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.grid(row=3, column=0, sticky="w", padx=24, pady=(0, 10))

        self.save_btn = ctk.CTkButton(
            buttons,
            text="Save Settings",
            width=140,
            fg_color=PALETTE.accent,
            hover_color=PALETTE.accent_hover,
            command=self.save_settings,
        )
        self.save_btn.grid(row=0, column=0, padx=(0, 10))

        self.reset_btn = ctk.CTkButton(
            buttons,
            text="Reset to Defaults",
            width=150,
            fg_color=PALETTE.neutral_btn,
            hover_color=PALETTE.neutral_btn_hover,
            text_color=PALETTE.text_primary,
            command=self.reset_settings,
        )
        self.reset_btn.grid(row=0, column=1)

        self.feedback_label = ctk.CTkLabel(
            self,
            text="",
            font=FONT_BODY,
            text_color=PALETTE.text_secondary,
            anchor="w",
            wraplength=760,
        )
        self.feedback_label.grid(row=4, column=0, sticky="ew", padx=24, pady=(0, 14))

    def refresh_data(self) -> None:
        """Load settings from disk without silently overwriting corrupted files."""
        if self._app.is_closed:
            return
        try:
            current = self._app.settings.load()
            self.corruption_banner.configure(text="")
        except SettingsError as exc:
            current = self._app.settings.load_or_default()
            self.corruption_banner.configure(
                text=(
                    f"Warning: {exc}. Displaying defaults in memory without overwriting "
                    "settings.json. Click 'Reset to Defaults' or 'Save Settings' to replace it."
                )
            )
        self._populate_form(current)

    def _populate_form(self, settings: AppSettings) -> None:
        self._set_entry(self.interval_entry, str(settings.default_interval_seconds))
        self._set_entry(self.timeout_entry, str(settings.ping_timeout_seconds))
        self._set_entry(self.attempts_entry, str(settings.ping_attempts))
        self.theme_var.set(settings.theme.value)
        self._set_entry(self.refresh_entry, str(settings.dashboard_refresh_seconds))

    @staticmethod
    def _set_entry(entry: ctk.CTkEntry, value: str) -> None:
        entry.delete(0, "end")
        entry.insert(0, value)

    def save_settings(self) -> None:
        """Validate form fields, save via :class:`SettingsService`, and apply."""
        if self._app.is_closed:
            return
        try:
            parsed = parse_settings_form(
                default_interval_text=self.interval_entry.get(),
                ping_timeout_text=self.timeout_entry.get(),
                ping_attempts_text=self.attempts_entry.get(),
                theme_text=self.theme_var.get(),
                dashboard_refresh_text=self.refresh_entry.get(),
            )
            saved = self._app.settings.save(parsed)
        except NetPulseError as exc:
            self.feedback_label.configure(text=str(exc), text_color=PALETTE.danger)
            return

        self.corruption_banner.configure(text="")
        self.feedback_label.configure(
            text="Settings saved successfully.",
            text_color=PALETTE.success,
        )
        if self._on_settings_applied is not None:
            self._on_settings_applied(saved)

    def reset_settings(self) -> None:
        """Explicitly replace persisted settings with defaults."""
        if self._app.is_closed:
            return
        try:
            defaults = self._app.settings.reset()
        except NetPulseError as exc:
            self.feedback_label.configure(text=str(exc), text_color=PALETTE.danger)
            return

        self._populate_form(defaults)
        self.corruption_banner.configure(text="")
        self.feedback_label.configure(
            text="Settings reset to defaults.",
            text_color=PALETTE.success,
        )
        if self._on_settings_applied is not None:
            self._on_settings_applied(defaults)
