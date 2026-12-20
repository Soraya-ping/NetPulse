"""Pure formatting and form-validation helpers for the NetPulse GUI."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from netpulse.application.dashboard_service import StatusSource
from netpulse.application.settings_service import AppSettings, ThemeMode
from netpulse.checks.target import validate_target
from netpulse.core.connectivity import ConnectivityResult
from netpulse.core.errors import ValidationError
from netpulse.core.models import (
    DEFAULT_INTERVAL_SECONDS,
    MAX_INTERVAL_SECONDS,
    MIN_INTERVAL_SECONDS,
    Device,
    DeviceStatus,
    MonitoringResult,
)

TIME_RANGE_LAST_24H = "Last 24 Hours"
TIME_RANGE_LAST_7D = "Last 7 Days"
TIME_RANGE_LAST_30D = "Last 30 Days"
TIME_RANGE_ALL_TIME = "All Time"
TIME_RANGE_CUSTOM = "Custom"

TIME_RANGE_PRESETS: tuple[str, ...] = (
    TIME_RANGE_LAST_24H,
    TIME_RANGE_LAST_7D,
    TIME_RANGE_LAST_30D,
    TIME_RANGE_ALL_TIME,
    TIME_RANGE_CUSTOM,
)


def format_latency(
    latency_ms: float | None,
    *,
    latency_below_ms: float | None = None,
) -> str:
    """Format a latency measurement honestly for table/card display."""
    if latency_ms is not None:
        return f"{latency_ms:.1f} ms"
    if latency_below_ms is not None:
        return f"< {latency_below_ms:g} ms"
    return "--"


def format_packet_loss(packet_loss_percent: float | None) -> str:
    """Format a packet-loss percentage for display."""
    if packet_loss_percent is None:
        return "--"
    if packet_loss_percent.is_integer():
        return f"{int(packet_loss_percent)}%"
    return f"{packet_loss_percent:.1f}%"


def format_availability(availability_percent: float | None) -> str:
    """Format overall availability percentage, returning '--' when undefined."""
    if availability_percent is None:
        return "--"
    return f"{availability_percent:.1f}%"


def format_timestamp(ts: datetime | None) -> str:
    """Format a timezone-aware timestamp into a readable local string."""
    if ts is None:
        return "Never"
    local_ts = ts.astimezone() if ts.tzinfo is not None else ts
    return local_ts.strftime("%Y-%m-%d %H:%M:%S")


def format_status_label(status: DeviceStatus | None) -> str:
    """Return an uppercase status string."""
    if status is None:
        return DeviceStatus.UNKNOWN.value.upper()
    return status.value.upper()


def format_status_source(source: StatusSource) -> str:
    """Human-readable label for whether a status is live or historical."""
    if source is StatusSource.LIVE:
        return "Live"
    if source is StatusSource.HISTORY:
        return "History"
    return "No history"


def format_device_choice(device: Device) -> str:
    """Format a device label for dropdown selectors, marking archived devices."""
    tag = " [Archived]" if device.is_archived else ""
    return f"{device.name}{tag} ({device.address})"


def format_connectivity_summary(result: ConnectivityResult) -> dict[str, str]:
    """Convert a :class:`ConnectivityResult` into display-ready strings."""
    return {
        "target": result.target,
        "status": format_status_label(result.status),
        "resolved_ip": result.resolved_ip or "--",
        "latency": format_latency(
            result.latency_ms,
            latency_below_ms=result.latency_below_ms,
        ),
        "packet_loss": format_packet_loss(result.packet_loss_percent),
        "checked_at": format_timestamp(result.checked_at),
        "error": result.error_message or "",
    }


def format_history_row(
    result: MonitoringResult,
    device_name: str,
) -> tuple[str, str, str, str, str, str]:
    """Format one :class:`MonitoringResult` as a 6-column table row."""
    return (
        device_name,
        format_timestamp(result.checked_at),
        format_status_label(result.status),
        format_latency(result.latency_ms),
        format_packet_loss(result.packet_loss_percent),
        result.error_message or "",
    )


def format_latency_breakdown(
    min_ms: float | None,
    max_ms: float | None,
    p95_ms: float | None,
) -> str:
    """Format min/max/p95 latency summary text for analytics cards."""
    if min_ms is None or max_ms is None:
        return "No latency samples"
    p95_part = f" | P95 {p95_ms:.1f} ms" if p95_ms is not None else ""
    return f"Min {min_ms:.1f} | Max {max_ms:.1f} ms{p95_part}"


def format_default_export_filename(
    label: str,
    *,
    now: datetime | None = None,
) -> str:
    """Suggest a filesystem-safe CSV filename for a device or fleet export."""
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", label.strip()).strip("_").lower()
    if not slug:
        slug = "netpulse_history"
    stamp = (now or datetime.now(UTC)).astimezone(UTC).strftime("%Y%m%d_%H%M%S")
    return f"netpulse_{slug}_{stamp}.csv"


def _parse_iso_date(raw: str, field_label: str) -> date:
    text = raw.strip()
    if not text:
        raise ValidationError(f"{field_label} is required (YYYY-MM-DD).")
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ValidationError(f"{field_label} must use YYYY-MM-DD format, got {raw!r}.") from None


def resolve_time_range(
    preset: str,
    *,
    start_date_text: str = "",
    end_date_text: str = "",
    now: datetime | None = None,
) -> tuple[datetime | None, datetime | None]:
    """Convert a GUI time-range preset or custom dates into UTC ``[since, until)`` bounds.

    Custom date inputs use ``YYYY-MM-DD`` in the local timezone:
      * ``start_date`` is inclusive starting at ``00:00:00`` local time.
      * ``end_date`` is inclusive through the end of that day (represented as an
        exclusive ``until`` bound at ``00:00:00`` on ``end_date + 1 day``).
    """
    reference = (now or datetime.now(UTC)).astimezone(UTC)

    if preset == TIME_RANGE_ALL_TIME:
        return None, None
    if preset == TIME_RANGE_LAST_24H:
        return reference - timedelta(hours=24), reference
    if preset == TIME_RANGE_LAST_7D:
        return reference - timedelta(days=7), reference
    if preset == TIME_RANGE_LAST_30D:
        return reference - timedelta(days=30), reference
    if preset == TIME_RANGE_CUSTOM:
        local_tz = datetime.now().astimezone().tzinfo or UTC
        since_dt: datetime | None = None
        until_dt: datetime | None = None

        start_raw = start_date_text.strip()
        end_raw = end_date_text.strip()
        if not start_raw and not end_raw:
            raise ValidationError("Enter a start date, end date, or both (YYYY-MM-DD).")

        if start_raw:
            start_day = _parse_iso_date(start_raw, "Start date")
            since_dt = datetime.combine(start_day, time.min, tzinfo=local_tz).astimezone(UTC)
        if end_raw:
            end_day = _parse_iso_date(end_raw, "End date")
            next_day = end_day + timedelta(days=1)
            until_dt = datetime.combine(next_day, time.min, tzinfo=local_tz).astimezone(UTC)

        if since_dt is not None and until_dt is not None and since_dt >= until_dt:
            raise ValidationError("Start date must be on or before end date.")
        return since_dt, until_dt

    raise ValidationError(f"Unsupported time range preset: {preset!r}")


@dataclass(frozen=True, slots=True)
class DeviceFormData:
    """Validated values parsed from the Add/Edit Device form."""

    name: str
    address: str
    interval_seconds: int
    enabled: bool


def parse_device_form(
    *,
    name: str,
    address: str,
    interval_text: str,
    enabled: bool,
) -> DeviceFormData:
    """Validate raw GUI form inputs for adding or editing a device."""
    cleaned_name = name.strip()
    if not cleaned_name:
        raise ValidationError("Device name is required.")

    cleaned_address = address.strip()
    if not cleaned_address:
        raise ValidationError("IP address or hostname is required.")
    validated = validate_target(cleaned_address)

    raw_interval = interval_text.strip()
    if not raw_interval:
        interval = DEFAULT_INTERVAL_SECONDS
    else:
        try:
            interval = int(raw_interval)
        except ValueError:
            raise ValidationError(
                "Monitoring interval must be a whole number of seconds."
            ) from None
        if interval < MIN_INTERVAL_SECONDS or interval > MAX_INTERVAL_SECONDS:
            raise ValidationError(
                f"Monitoring interval must be between {MIN_INTERVAL_SECONDS} "
                f"and {MAX_INTERVAL_SECONDS} seconds."
            )

    return DeviceFormData(
        name=cleaned_name,
        address=validated.original,
        interval_seconds=interval,
        enabled=bool(enabled),
    )


def parse_settings_form(
    *,
    default_interval_text: str,
    ping_timeout_text: str,
    ping_attempts_text: str,
    theme_text: str,
    dashboard_refresh_text: str,
) -> AppSettings:
    """Parse and validate raw Settings page inputs into :class:`AppSettings`."""

    def _parse_int(raw: str, label: str) -> int:
        stripped = raw.strip()
        if not stripped:
            raise ValidationError(f"{label} is required.")
        try:
            return int(stripped)
        except ValueError:
            raise ValidationError(f"{label} must be a whole number.") from None

    interval = _parse_int(default_interval_text, "Default monitoring interval")
    timeout = _parse_int(ping_timeout_text, "Ping timeout")
    attempts = _parse_int(ping_attempts_text, "Ping attempts")
    refresh = _parse_int(dashboard_refresh_text, "Dashboard refresh interval")

    try:
        theme = ThemeMode(theme_text.strip().lower())
    except ValueError:
        raise ValidationError(f"Unsupported theme: {theme_text!r}") from None

    return AppSettings(
        default_interval_seconds=interval,
        ping_timeout_seconds=timeout,
        ping_attempts=attempts,
        theme=theme,
        dashboard_refresh_seconds=refresh,
    )
