"""Modal dialogs for adding, editing, and archiving devices."""

from __future__ import annotations

from collections.abc import Callable

import customtkinter as ctk

from netpulse.core.errors import NetPulseError
from netpulse.core.models import DEFAULT_INTERVAL_SECONDS, Device
from netpulse.gui.formatters import DeviceFormData, parse_device_form
from netpulse.gui.theme import (
    FONT_BODY,
    FONT_BODY_BOLD,
    FONT_SECTION,
    FONT_SMALL,
    PALETTE,
)


class DeviceDialog(ctk.CTkToplevel):
    """Modal Add/Edit Device dialog with inline validation."""

    def __init__(
        self,
        master: object,
        *,
        on_submit: Callable[[DeviceFormData], None],
        device: Device | None = None,
        default_interval_seconds: int = DEFAULT_INTERVAL_SECONDS,
    ) -> None:
        super().__init__(master)
        self._on_submit = on_submit
        self._device = device

        is_edit = device is not None
        self.title("Edit Device" if is_edit else "Add Device")
        self.geometry("440x360")
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()

        self.grid_columnconfigure(0, weight=1)

        header = ctk.CTkLabel(
            self,
            text="Edit Device" if is_edit else "Add New Device",
            font=FONT_SECTION,
            text_color=PALETTE.text_primary,
            anchor="w",
        )
        header.grid(row=0, column=0, sticky="ew", padx=20, pady=(18, 12))

        form = ctk.CTkFrame(self, fg_color="transparent")
        form.grid(row=1, column=0, sticky="ew", padx=20)
        form.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(form, text="Device Name", font=FONT_BODY_BOLD, anchor="w").grid(
            row=0, column=0, sticky="w", pady=(0, 4)
        )
        self.name_entry = ctk.CTkEntry(form, placeholder_text="e.g. Core Router")
        self.name_entry.grid(row=1, column=0, sticky="ew", pady=(0, 10))

        ctk.CTkLabel(form, text="IPv4 Address or Hostname", font=FONT_BODY_BOLD, anchor="w").grid(
            row=2, column=0, sticky="w", pady=(0, 4)
        )
        self.address_entry = ctk.CTkEntry(form, placeholder_text="e.g. 192.168.1.1 or gateway.lan")
        self.address_entry.grid(row=3, column=0, sticky="ew", pady=(0, 10))

        ctk.CTkLabel(
            form, text="Monitoring Interval (seconds)", font=FONT_BODY_BOLD, anchor="w"
        ).grid(row=4, column=0, sticky="w", pady=(0, 4))
        self.interval_entry = ctk.CTkEntry(form, placeholder_text=str(default_interval_seconds))
        self.interval_entry.grid(row=5, column=0, sticky="ew", pady=(0, 10))

        self.enabled_var = ctk.BooleanVar(value=True if device is None else device.enabled)
        self.enabled_checkbox = ctk.CTkCheckBox(
            form,
            text="Enabled for continuous monitoring",
            variable=self.enabled_var,
            font=FONT_BODY,
        )
        self.enabled_checkbox.grid(row=6, column=0, sticky="w", pady=(2, 8))

        if device is not None:
            self.name_entry.insert(0, device.name)
            self.address_entry.insert(0, device.address)
            self.interval_entry.insert(0, str(device.interval_seconds))
        else:
            self.interval_entry.insert(0, str(default_interval_seconds))

        self.error_label = ctk.CTkLabel(
            self,
            text="",
            font=FONT_SMALL,
            text_color=PALETTE.danger,
            anchor="w",
            wraplength=400,
        )
        self.error_label.grid(row=2, column=0, sticky="ew", padx=20, pady=(0, 8))

        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.grid(row=3, column=0, sticky="ew", padx=20, pady=(4, 18))
        buttons.grid_columnconfigure((0, 1), weight=1)

        ctk.CTkButton(
            buttons,
            text="Cancel",
            fg_color=PALETTE.neutral_btn,
            hover_color=PALETTE.neutral_btn_hover,
            text_color=PALETTE.text_primary,
            command=self.destroy,
        ).grid(row=0, column=0, sticky="ew", padx=(0, 8))

        ctk.CTkButton(
            buttons,
            text="Save Changes" if is_edit else "Add Device",
            fg_color=PALETTE.accent,
            hover_color=PALETTE.accent_hover,
            command=self._handle_submit,
        ).grid(row=0, column=1, sticky="ew", padx=(8, 0))

    def _handle_submit(self) -> None:
        try:
            form_data = parse_device_form(
                name=self.name_entry.get(),
                address=self.address_entry.get(),
                interval_text=self.interval_entry.get(),
                enabled=bool(self.enabled_var.get()),
            )
            self._on_submit(form_data)
        except NetPulseError as exc:
            self.error_label.configure(text=str(exc))
            return
        self.destroy()


class ConfirmArchiveDialog(ctk.CTkToplevel):
    """Confirmation dialog explaining that archiving preserves monitoring history."""

    def __init__(
        self,
        master: object,
        *,
        device: Device,
        on_confirm: Callable[[], None],
    ) -> None:
        super().__init__(master)
        self._on_confirm = on_confirm
        self.title("Archive Device")
        self.geometry("420x210")
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()
        self.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            self,
            text=f"Archive '{device.name}'?",
            font=FONT_SECTION,
            text_color=PALETTE.text_primary,
            anchor="w",
        ).grid(row=0, column=0, sticky="ew", padx=20, pady=(18, 8))

        ctk.CTkLabel(
            self,
            text=(
                "Monitoring will stop for this device and it will be removed from the active "
                "device list. All historical monitoring records will be preserved."
            ),
            font=FONT_BODY,
            text_color=PALETTE.text_secondary,
            anchor="w",
            justify="left",
            wraplength=380,
        ).grid(row=1, column=0, sticky="ew", padx=20, pady=(0, 16))

        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.grid(row=2, column=0, sticky="ew", padx=20, pady=(0, 18))
        buttons.grid_columnconfigure((0, 1), weight=1)

        ctk.CTkButton(
            buttons,
            text="Cancel",
            fg_color=PALETTE.neutral_btn,
            hover_color=PALETTE.neutral_btn_hover,
            text_color=PALETTE.text_primary,
            command=self.destroy,
        ).grid(row=0, column=0, sticky="ew", padx=(0, 8))

        ctk.CTkButton(
            buttons,
            text="Archive Device",
            fg_color=PALETTE.danger,
            hover_color=PALETTE.danger_hover,
            command=self._handle_confirm,
        ).grid(row=0, column=1, sticky="ew", padx=(8, 0))

    def _handle_confirm(self) -> None:
        self._on_confirm()
        self.destroy()
