"""Unit tests for GUI theme helpers, formatters, and form validators."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from netpulse.application.dashboard_service import StatusSource
from netpulse.application.settings_service import ThemeMode
from netpulse.core.connectivity import ConnectivityResult
from netpulse.core.errors import ValidationError
from netpulse.core.models import (
    DEFAULT_INTERVAL_SECONDS,
    Device,
    DeviceStatus,
    MonitoringResult,
)
from netpulse.gui.formatters import (
    format_availability,
    format_connectivity_summary,
    format_device_choice,
    format_history_row,
    format_latency,
    format_packet_loss,
    format_status_label,
    format_status_source,
    format_timestamp,
    parse_device_form,
    parse_settings_form,
)
from netpulse.gui.theme import resolve_appearance_mode


def test_resolve_appearance_mode_defaults_to_dark_when_unsaved():
    assert resolve_appearance_mode(ThemeMode.SYSTEM, has_saved_file=False) == "dark"
    assert resolve_appearance_mode(ThemeMode.SYSTEM, has_saved_file=True) == "system"
    assert resolve_appearance_mode(ThemeMode.LIGHT, has_saved_file=True) == "light"
    assert resolve_appearance_mode(ThemeMode.DARK, has_saved_file=True) == "dark"


def test_format_latency_variants():
    assert format_latency(12.34) == "12.3 ms"
    assert format_latency(None, latency_below_ms=1.0) == "< 1 ms"
    assert format_latency(None) == "--"


def test_format_packet_loss_variants():
    assert format_packet_loss(0.0) == "0%"
    assert format_packet_loss(25.5) == "25.5%"
    assert format_packet_loss(None) == "--"


def test_format_availability_and_status_helpers():
    assert format_availability(None) == "--"
    assert format_availability(99.25) == "99.2%"
    assert format_status_label(None) == "UNKNOWN"
    assert format_status_label(DeviceStatus.DEGRADED) == "DEGRADED"
    assert format_status_source(StatusSource.LIVE) == "Live"
    assert format_status_source(StatusSource.HISTORY) == "History"
    assert format_status_source(StatusSource.NONE) == "No history"


def test_format_timestamp_handles_none_and_aware():
    assert format_timestamp(None) == "Never"
    ts = datetime(2026, 5, 1, 12, 30, 45, tzinfo=UTC)
    formatted = format_timestamp(ts)
    assert len(formatted) == 19
    assert formatted.count("-") == 2
    assert formatted.count(":") == 2


def test_format_device_choice_marks_archived():
    active = Device(id=1, name="Router", address="192.168.1.1")
    archived = Device(
        id=2,
        name="Old Switch",
        address="192.168.1.2",
        archived_at=datetime(2026, 5, 1, tzinfo=UTC),
    )
    assert format_device_choice(active) == "Router (192.168.1.1)"
    assert format_device_choice(archived) == "Old Switch [Archived] (192.168.1.2)"


def test_format_connectivity_summary_and_history_row():
    ts = datetime(2026, 5, 1, 10, 0, 0, tzinfo=UTC)
    conn = ConnectivityResult(
        target="example.com",
        resolved_ip="93.184.216.34",
        status=DeviceStatus.ONLINE,
        latency_ms=14.2,
        packet_loss_percent=0.0,
        checked_at=ts,
    )
    summary = format_connectivity_summary(conn)
    assert summary["target"] == "example.com"
    assert summary["status"] == "ONLINE"
    assert summary["resolved_ip"] == "93.184.216.34"
    assert summary["latency"] == "14.2 ms"
    assert summary["packet_loss"] == "0%"

    sub_ms = ConnectivityResult(
        target="127.0.0.1",
        resolved_ip="127.0.0.1",
        status=DeviceStatus.ONLINE,
        latency_below_ms=1.0,
        packet_loss_percent=0.0,
        checked_at=ts,
    )
    assert format_connectivity_summary(sub_ms)["latency"] == "< 1 ms"

    rec = MonitoringResult(
        id=10,
        device_id=1,
        status=DeviceStatus.OFFLINE,
        latency_ms=None,
        packet_loss_percent=100.0,
        error_message="Request timed out",
        checked_at=ts,
    )
    row = format_history_row(rec, "Core Router")
    assert row[0] == "Core Router"
    assert row[2] == "OFFLINE"
    assert row[3] == "--"
    assert row[4] == "100%"
    assert row[5] == "Request timed out"


def test_parse_device_form_valid_and_default_interval():
    form = parse_device_form(
        name="  Gateway  ",
        address=" 192.168.1.1 ",
        interval_text="",
        enabled=True,
    )
    assert form.name == "Gateway"
    assert form.address == "192.168.1.1"
    assert form.interval_seconds == DEFAULT_INTERVAL_SECONDS
    assert form.enabled is True


@pytest.mark.parametrize(
    ("name", "address", "interval_text"),
    [
        ("", "192.168.1.1", "30"),
        ("Router", "", "30"),
        ("Router", "http://bad/url", "30"),
        ("Router", "192.168.1.1", "abc"),
        ("Router", "192.168.1.1", "0"),
    ],
)
def test_parse_device_form_rejects_invalid_inputs(name, address, interval_text):
    with pytest.raises(ValidationError):
        parse_device_form(name=name, address=address, interval_text=interval_text, enabled=True)


def test_parse_settings_form_valid_and_invalid():
    settings = parse_settings_form(
        default_interval_text="45",
        ping_timeout_text="3",
        ping_attempts_text="4",
        theme_text="dark",
        dashboard_refresh_text="10",
    )
    assert settings.default_interval_seconds == 45
    assert settings.ping_timeout_seconds == 3
    assert settings.ping_attempts == 4
    assert settings.theme is ThemeMode.DARK
    assert settings.dashboard_refresh_seconds == 10

    with pytest.raises(ValidationError):
        parse_settings_form(
            default_interval_text="not-a-number",
            ping_timeout_text="3",
            ping_attempts_text="4",
            theme_text="dark",
            dashboard_refresh_text="10",
        )

    with pytest.raises(ValidationError):
        parse_settings_form(
            default_interval_text="45",
            ping_timeout_text="3",
            ping_attempts_text="4",
            theme_text="neon",
            dashboard_refresh_text="10",
        )
