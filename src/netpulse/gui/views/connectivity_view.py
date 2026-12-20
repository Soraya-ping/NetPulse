"""On-demand connectivity checker view backed by M2 ConnectivityChecker."""

from __future__ import annotations

import customtkinter as ctk

from netpulse.application import NetPulseApplication
from netpulse.checks.connectivity import ConnectivityChecker
from netpulse.core.errors import NetPulseError
from netpulse.core.models import DeviceStatus
from netpulse.gui.controllers import CheckOutcome, ConnectivityCheckRunner
from netpulse.gui.formatters import format_connectivity_summary
from netpulse.gui.theme import (
    FONT_BODY,
    FONT_BODY_BOLD,
    FONT_SECTION,
    FONT_SUBTITLE,
    FONT_TITLE,
    PALETTE,
)
from netpulse.gui.views.base_view import BaseView
from netpulse.gui.widgets import StatusBadge

POLL_INTERVAL_MS = 100


class ConnectivityView(BaseView):
    """Run a non-blocking connectivity check against a single IPv4 or hostname."""

    def __init__(
        self,
        master: object,
        app: NetPulseApplication,
        *,
        runner: ConnectivityCheckRunner | None = None,
    ) -> None:
        super().__init__(master, app)
        self._runner = (
            runner if runner is not None else ConnectivityCheckRunner(self._build_checker)
        )
        self._poll_job: str | None = None
        self._closed = False

        self.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=24, pady=(20, 12))
        ctk.CTkLabel(
            header,
            text="Connectivity Check",
            font=FONT_TITLE,
            text_color=PALETTE.text_primary,
            anchor="w",
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            header,
            text="Test reachability, DNS resolution, latency, and packet loss for one host",
            font=FONT_SUBTITLE,
            text_color=PALETTE.text_secondary,
            anchor="w",
        ).grid(row=1, column=0, sticky="w")

        input_card = ctk.CTkFrame(
            self,
            fg_color=PALETTE.bg_surface,
            border_color=PALETTE.border,
            border_width=1,
            corner_radius=10,
        )
        input_card.grid(row=1, column=0, sticky="ew", padx=24, pady=(0, 16))
        input_card.grid_columnconfigure(0, weight=1)

        self.target_entry = ctk.CTkEntry(
            input_card,
            placeholder_text="Enter IPv4 address or hostname (e.g. 8.8.8.8 or example.com)",
            height=38,
            font=FONT_BODY,
        )
        self.target_entry.grid(row=0, column=0, sticky="ew", padx=(16, 10), pady=16)
        self.target_entry.bind("<Return>", lambda _e: self.start_check())

        self.check_btn = ctk.CTkButton(
            input_card,
            text="Run Check",
            width=130,
            height=38,
            fg_color=PALETTE.accent,
            hover_color=PALETTE.accent_hover,
            command=self.start_check,
        )
        self.check_btn.grid(row=0, column=1, padx=(0, 16), pady=16)

        self.status_message = ctk.CTkLabel(
            self,
            text="",
            font=FONT_BODY,
            text_color=PALETTE.text_secondary,
            anchor="w",
        )
        self.status_message.grid(row=2, column=0, sticky="ew", padx=24, pady=(0, 12))

        result_card = ctk.CTkFrame(
            self,
            fg_color=PALETTE.bg_surface,
            border_color=PALETTE.border,
            border_width=1,
            corner_radius=10,
        )
        result_card.grid(row=3, column=0, sticky="ew", padx=24, pady=(0, 16))
        result_card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            result_card,
            text="Check Result",
            font=FONT_SECTION,
            text_color=PALETTE.text_primary,
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=18, pady=(16, 10))

        self.status_badge = StatusBadge(result_card, status=DeviceStatus.UNKNOWN, width=110)
        self.status_badge.grid(row=0, column=1, sticky="e", padx=18, pady=(16, 10))

        self._value_labels: dict[str, ctk.CTkLabel] = {}
        fields = [
            ("target", "Target"),
            ("resolved_ip", "Resolved IP"),
            ("latency", "Latency"),
            ("packet_loss", "Packet Loss"),
            ("checked_at", "Checked At"),
            ("error", "Message"),
        ]
        for row_idx, (key, label_text) in enumerate(fields, start=1):
            ctk.CTkLabel(
                result_card,
                text=label_text,
                font=FONT_BODY_BOLD,
                text_color=PALETTE.text_secondary,
                anchor="w",
                width=130,
            ).grid(row=row_idx, column=0, sticky="w", padx=18, pady=6)

            val_lbl = ctk.CTkLabel(
                result_card,
                text="--",
                font=FONT_BODY,
                text_color=PALETTE.text_primary,
                anchor="w",
                wraplength=540,
            )
            val_lbl.grid(row=row_idx, column=1, sticky="ew", padx=(8, 18), pady=6)
            self._value_labels[key] = val_lbl

        ctk.CTkLabel(result_card, text="", height=8).grid(row=len(fields) + 1, column=0)

    def _build_checker(self) -> ConnectivityChecker:
        settings = self._app.settings.get()
        return ConnectivityChecker(
            attempts=settings.ping_attempts,
            timeout_seconds=settings.ping_timeout_seconds,
        )

    def start_check(self) -> None:
        """Validate target and launch a background connectivity check."""
        if self._closed or self._app.is_closed:
            return
        raw_target = self.target_entry.get().strip()
        try:
            self._runner.start_check(raw_target)
        except NetPulseError as exc:
            self.status_message.configure(text=str(exc), text_color=PALETTE.danger)
            return

        self.check_btn.configure(state="disabled", text="Checking...")
        self.status_message.configure(
            text=f"Running connectivity check for {raw_target}...",
            text_color=PALETTE.text_secondary,
        )
        self._schedule_poll()

    def _schedule_poll(self) -> None:
        if self._closed:
            return
        self._cancel_poll()
        self._poll_job = self.after(POLL_INTERVAL_MS, self._poll_worker)

    def _cancel_poll(self) -> None:
        if self._poll_job is not None:
            try:
                self.after_cancel(self._poll_job)
            except Exception:
                pass
            self._poll_job = None

    def _poll_worker(self) -> None:
        self._cancel_poll()
        if self._closed or not self.winfo_exists():
            return

        outcomes = self._runner.poll_results()
        if outcomes:
            self.apply_outcome(outcomes[-1])
            return

        if self._runner.is_running:
            self._schedule_poll()

    def apply_outcome(self, outcome: CheckOutcome) -> None:
        """Render a completed :class:`CheckOutcome` on the Tkinter main thread."""
        self.check_btn.configure(state="normal", text="Run Check")
        if outcome.error is not None:
            self.status_badge.set_status(DeviceStatus.UNKNOWN)
            self.status_message.configure(text=outcome.error, text_color=PALETTE.danger)
            self._value_labels["target"].configure(text=outcome.target)
            self._value_labels["resolved_ip"].configure(text="--")
            self._value_labels["latency"].configure(text="--")
            self._value_labels["packet_loss"].configure(text="--")
            self._value_labels["checked_at"].configure(text="--")
            self._value_labels["error"].configure(text=outcome.error)
            return

        if outcome.result is None:
            return

        summary = format_connectivity_summary(outcome.result)
        self.status_badge.set_status(outcome.result.status)
        self._value_labels["target"].configure(text=summary["target"])
        self._value_labels["resolved_ip"].configure(text=summary["resolved_ip"])
        self._value_labels["latency"].configure(text=summary["latency"])
        self._value_labels["packet_loss"].configure(text=summary["packet_loss"])
        self._value_labels["checked_at"].configure(text=summary["checked_at"])
        self._value_labels["error"].configure(text=summary["error"] or "None")
        self.status_message.configure(
            text=f"Check completed for {summary['target']}: {summary['status']}.",
            text_color=PALETTE.text_secondary,
        )

    def cleanup(self) -> None:
        self._closed = True
        self._cancel_poll()
