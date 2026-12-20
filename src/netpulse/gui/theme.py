"""Centralized color palette, typography, and spacing for the NetPulse GUI."""

from __future__ import annotations

from dataclasses import dataclass

from netpulse.application.settings_service import ThemeMode
from netpulse.core.models import DeviceStatus

APP_TITLE = "NetPulse"
DEFAULT_WINDOW_WIDTH = 1200
DEFAULT_WINDOW_HEIGHT = 760
MIN_WINDOW_WIDTH = 960
MIN_WINDOW_HEIGHT = 620
SIDEBAR_WIDTH = 220


@dataclass(frozen=True, slots=True)
class ThemePalette:
    """Adaptive (light, dark) color pairs used across CustomTkinter widgets."""

    bg_app: tuple[str, str] = ("#F3F4F6", "#0F172A")
    bg_sidebar: tuple[str, str] = ("#E5E7EB", "#111827")
    bg_surface: tuple[str, str] = ("#FFFFFF", "#1E293B")
    bg_surface_alt: tuple[str, str] = ("#F8FAFC", "#172033")
    bg_row_selected: tuple[str, str] = ("#DBEAFE", "#1D4ED8")
    border: tuple[str, str] = ("#CBD5E1", "#334155")

    text_primary: tuple[str, str] = ("#0F172A", "#F8FAFC")
    text_secondary: tuple[str, str] = ("#475569", "#94A3B8")
    text_muted: tuple[str, str] = ("#64748B", "#64748B")

    accent: tuple[str, str] = ("#2563EB", "#3B82F6")
    accent_hover: tuple[str, str] = ("#1D4ED8", "#2563EB")
    danger: tuple[str, str] = ("#DC2626", "#EF4444")
    danger_hover: tuple[str, str] = ("#B91C1C", "#DC2626")
    success: tuple[str, str] = ("#16A34A", "#22C55E")
    warning: tuple[str, str] = ("#D97706", "#F59E0B")
    neutral_btn: tuple[str, str] = ("#E2E8F0", "#334155")
    neutral_btn_hover: tuple[str, str] = ("#CBD5E1", "#475569")


PALETTE = ThemePalette()

STATUS_COLORS: dict[DeviceStatus, tuple[str, str]] = {
    DeviceStatus.ONLINE: ("#15803D", "#16A34A"),
    DeviceStatus.DEGRADED: ("#B45309", "#D97706"),
    DeviceStatus.OFFLINE: ("#B91C1C", "#DC2626"),
    DeviceStatus.UNKNOWN: ("#475569", "#475569"),
}

FONT_FAMILY = "Segoe UI"
FONT_TITLE = (FONT_FAMILY, 22, "bold")
FONT_SUBTITLE = (FONT_FAMILY, 13)
FONT_SECTION = (FONT_FAMILY, 15, "bold")
FONT_BODY = (FONT_FAMILY, 13)
FONT_BODY_BOLD = (FONT_FAMILY, 13, "bold")
FONT_SMALL = (FONT_FAMILY, 11)
FONT_METRIC_VALUE = (FONT_FAMILY, 26, "bold")
FONT_METRIC_LABEL = (FONT_FAMILY, 12)


def resolve_appearance_mode(theme: ThemeMode, *, has_saved_file: bool = True) -> str:
    """Map :class:`ThemeMode` to a CustomTkinter appearance mode string.

    NetPulse uses a dark modern interface by default when no custom theme has
    been saved yet; once the user saves a preference, ``system``, ``light``,
    and ``dark`` are respected directly.
    """
    if not has_saved_file and theme is ThemeMode.SYSTEM:
        return "dark"
    if theme is ThemeMode.LIGHT:
        return "light"
    if theme is ThemeMode.DARK:
        return "dark"
    return "system"
