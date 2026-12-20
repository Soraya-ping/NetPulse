"""Reusable scrollable table widget with row selection and empty state."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import customtkinter as ctk

from netpulse.core.models import DeviceStatus
from netpulse.gui.theme import (
    FONT_BODY,
    FONT_BODY_BOLD,
    FONT_SMALL,
    PALETTE,
    STATUS_COLORS,
)


@dataclass(frozen=True, slots=True)
class TableColumn:
    """Column specification for :class:`DataTable`."""

    header: str
    weight: int = 1
    anchor: str = "w"
    is_status: bool = False


class DataTable(ctk.CTkFrame):
    """Scrollable multi-column table supporting single-row selection."""

    def __init__(
        self,
        master: object,
        *,
        columns: Sequence[TableColumn],
        empty_message: str = "No records to display.",
        selectable: bool = False,
        on_select: Callable[[Any], None] | None = None,
        height: int = 240,
    ) -> None:
        super().__init__(
            master,
            fg_color=PALETTE.bg_surface,
            border_color=PALETTE.border,
            border_width=1,
            corner_radius=10,
        )
        self._columns = tuple(columns)
        self._empty_message = empty_message
        self._selectable = selectable
        self._on_select = on_select
        self._selected_key: Any = None
        self._row_frames: dict[Any, tuple[ctk.CTkFrame, int]] = {}
        self._rows_data: list[tuple[Any, tuple[str, ...]]] = []

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self._header_frame = ctk.CTkFrame(
            self,
            fg_color=PALETTE.bg_surface_alt,
            corner_radius=8,
        )
        self._header_frame.grid(row=0, column=0, sticky="ew", padx=8, pady=(8, 4))
        for idx, col in enumerate(self._columns):
            self._header_frame.grid_columnconfigure(idx, weight=col.weight)
            lbl = ctk.CTkLabel(
                self._header_frame,
                text=col.header,
                font=FONT_BODY_BOLD,
                text_color=PALETTE.text_secondary,
                anchor=col.anchor,
            )
            lbl.grid(row=0, column=idx, sticky="ew", padx=8, pady=6)

        self._body = ctk.CTkScrollableFrame(
            self,
            fg_color="transparent",
            height=height,
        )
        self._body.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 8))
        self._body.grid_columnconfigure(0, weight=1)

        self._render_empty()

    @property
    def selected_key(self) -> Any:
        """Key of the currently selected row, or None."""
        return self._selected_key

    def set_rows(
        self,
        rows: Sequence[tuple[Any, Sequence[str]]],
        *,
        preserve_selection: bool = True,
    ) -> None:
        """Replace all table rows while optionally preserving current selection."""
        previous_key = self._selected_key if preserve_selection else None
        self._rows_data = [(key, tuple(vals)) for key, vals in rows]
        self._row_frames.clear()

        for child in self._body.winfo_children():
            child.destroy()

        if not self._rows_data:
            self._selected_key = None
            self._render_empty()
            return

        valid_keys = {key for key, _ in self._rows_data}
        self._selected_key = previous_key if previous_key in valid_keys else None

        for row_idx, (key, values) in enumerate(self._rows_data):
            bg = self._row_bg(key, row_idx)
            row_frame = ctk.CTkFrame(self._body, fg_color=bg, corner_radius=6)
            row_frame.grid(row=row_idx, column=0, sticky="ew", pady=2)
            for col_idx, col in enumerate(self._columns):
                row_frame.grid_columnconfigure(col_idx, weight=col.weight)
                cell_text = values[col_idx] if col_idx < len(values) else ""
                cell = self._build_cell(row_frame, col, cell_text)
                cell.grid(row=0, column=col_idx, sticky="ew", padx=8, pady=6)
                if self._selectable:
                    cell.bind("<Button-1>", lambda _e, k=key: self.select_key(k))
            if self._selectable:
                row_frame.bind("<Button-1>", lambda _e, k=key: self.select_key(k))
            self._row_frames[key] = (row_frame, row_idx)

    def select_key(self, key: Any) -> None:
        """Highlight the row matching ``key`` and notify ``on_select``."""
        if not self._selectable or key not in self._row_frames:
            return
        self._selected_key = key
        for row_key, (frame, idx) in self._row_frames.items():
            frame.configure(fg_color=self._row_bg(row_key, idx))
        if self._on_select is not None:
            self._on_select(key)

    def _row_bg(self, key: Any, row_idx: int) -> tuple[str, str] | str:
        if self._selectable and key == self._selected_key:
            return PALETTE.bg_row_selected
        return PALETTE.bg_surface_alt if row_idx % 2 == 1 else "transparent"

    def _build_cell(
        self,
        parent: ctk.CTkFrame,
        col: TableColumn,
        text: str,
    ) -> ctk.CTkLabel:
        if col.is_status:
            try:
                status = DeviceStatus(text.strip().lower())
                color = STATUS_COLORS[status]
            except ValueError:
                color = PALETTE.text_secondary
            return ctk.CTkLabel(
                parent,
                text=text,
                font=(FONT_SMALL[0], FONT_SMALL[1], "bold"),
                text_color=color,
                anchor=col.anchor,
            )
        return ctk.CTkLabel(
            parent,
            text=text,
            font=FONT_BODY,
            text_color=PALETTE.text_primary,
            anchor=col.anchor,
        )

    def _render_empty(self) -> None:
        lbl = ctk.CTkLabel(
            self._body,
            text=self._empty_message,
            font=FONT_BODY,
            text_color=PALETTE.text_muted,
            anchor="center",
        )
        lbl.grid(row=0, column=0, sticky="ew", pady=28)
