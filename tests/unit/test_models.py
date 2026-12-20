"""Unit tests for core models and enums (no database)."""

import dataclasses
from datetime import UTC, datetime, timedelta, timezone

import pytest

from netpulse.core import Device, DeviceStatus, MonitoringResult, ValidationError

NOW = datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC)


class TestDeviceStatus:
    def test_values(self):
        assert [s.value for s in DeviceStatus] == ["unknown", "online", "degraded", "offline"]

    def test_is_string_enum(self):
        assert DeviceStatus("online") is DeviceStatus.ONLINE
        assert DeviceStatus.OFFLINE == "offline"

    def test_unknown_value_rejected(self):
        with pytest.raises(ValueError):
            DeviceStatus("broken")


class TestDevice:
    def test_defaults(self):
        device = Device(name="Router", address="192.168.1.1")
        assert device.interval_seconds == 30
        assert device.enabled is True
        assert device.id is None
        assert device.created_at is None

    def test_strips_whitespace(self):
        device = Device(name="  Router  ", address="  192.168.1.1 ")
        assert device.name == "Router"
        assert device.address == "192.168.1.1"

    def test_is_immutable(self):
        device = Device(name="Router", address="192.168.1.1")
        with pytest.raises(dataclasses.FrozenInstanceError):
            device.name = "Other"  # type: ignore[misc]

    def test_created_at_normalized_to_utc(self):
        tz = timezone(timedelta(hours=8))
        device = Device(name="a", address="b", created_at=datetime(2026, 1, 1, 8, 0, tzinfo=tz))
        assert device.created_at == datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
        assert device.created_at.utcoffset() == timedelta(0)

    @pytest.mark.parametrize("name", ["", "   ", "x" * 101])
    def test_invalid_name(self, name):
        with pytest.raises(ValidationError):
            Device(name=name, address="1.1.1.1")

    @pytest.mark.parametrize("address", ["", "  ", "bad host", "x" * 254, "a\tb"])
    def test_invalid_address(self, address):
        with pytest.raises(ValidationError):
            Device(name="n", address=address)

    @pytest.mark.parametrize("interval", [0, -5, 86_401, 1.5, "30", True, None])
    def test_invalid_interval(self, interval):
        with pytest.raises(ValidationError):
            Device(name="n", address="1.1.1.1", interval_seconds=interval)

    @pytest.mark.parametrize("interval", [1, 30, 86_400])
    def test_valid_interval_bounds(self, interval):
        assert Device(name="n", address="1.1.1.1", interval_seconds=interval)

    def test_naive_created_at_rejected(self):
        with pytest.raises(ValidationError):
            Device(name="n", address="a", created_at=datetime(2026, 1, 1))

    def test_non_string_name_rejected(self):
        with pytest.raises(ValidationError):
            Device(name=123, address="a")  # type: ignore[arg-type]

    def test_non_bool_enabled_rejected(self):
        with pytest.raises(ValidationError):
            Device(name="n", address="a", enabled=1)  # type: ignore[arg-type]

    @pytest.mark.parametrize("device_id", [0, -1, "1", True])
    def test_invalid_id(self, device_id):
        with pytest.raises(ValidationError):
            Device(name="n", address="a", id=device_id)

    def test_validation_error_is_value_error(self):
        with pytest.raises(ValueError):
            Device(name="", address="a")


class TestMonitoringResult:
    def test_minimal(self):
        result = MonitoringResult(device_id=1, checked_at=NOW, status=DeviceStatus.OFFLINE)
        assert result.latency_ms is None
        assert result.packet_loss_percent is None
        assert result.error_message is None
        assert result.id is None

    def test_status_string_is_coerced(self):
        result = MonitoringResult(device_id=1, checked_at=NOW, status="online")  # type: ignore[arg-type]
        assert result.status is DeviceStatus.ONLINE

    def test_numbers_become_floats(self):
        result = MonitoringResult(
            device_id=1,
            checked_at=NOW,
            status=DeviceStatus.ONLINE,
            latency_ms=12,
            packet_loss_percent=0,
        )
        assert isinstance(result.latency_ms, float)
        assert isinstance(result.packet_loss_percent, float)

    def test_checked_at_normalized_to_utc(self):
        tz = timezone(timedelta(hours=-5))
        result = MonitoringResult(
            device_id=1,
            checked_at=datetime(2026, 12, 18, 7, 0, tzinfo=tz),
            status=DeviceStatus.ONLINE,
        )
        assert result.checked_at == NOW
        assert result.checked_at.utcoffset() == timedelta(0)

    def test_is_immutable(self):
        result = MonitoringResult(device_id=1, checked_at=NOW, status=DeviceStatus.ONLINE)
        with pytest.raises(dataclasses.FrozenInstanceError):
            result.latency_ms = 1.0  # type: ignore[misc]

    def test_naive_checked_at_rejected(self):
        with pytest.raises(ValidationError):
            MonitoringResult(device_id=1, checked_at=datetime(2026, 1, 1), status="online")

    def test_invalid_status_rejected(self):
        with pytest.raises(ValidationError):
            MonitoringResult(device_id=1, checked_at=NOW, status="fine")  # type: ignore[arg-type]

    @pytest.mark.parametrize("device_id", [0, -3, "1", None, True])
    def test_invalid_device_id(self, device_id):
        with pytest.raises(ValidationError):
            MonitoringResult(device_id=device_id, checked_at=NOW, status="online")

    @pytest.mark.parametrize("latency", [-0.1, float("nan"), float("inf"), "5", True])
    def test_invalid_latency(self, latency):
        with pytest.raises(ValidationError):
            MonitoringResult(device_id=1, checked_at=NOW, status="online", latency_ms=latency)

    @pytest.mark.parametrize("loss", [-1, 100.1, float("nan"), "0"])
    def test_invalid_packet_loss(self, loss):
        with pytest.raises(ValidationError):
            MonitoringResult(device_id=1, checked_at=NOW, status="online", packet_loss_percent=loss)

    @pytest.mark.parametrize("loss", [0, 50, 100])
    def test_valid_packet_loss_bounds(self, loss):
        assert MonitoringResult(
            device_id=1, checked_at=NOW, status="degraded", packet_loss_percent=loss
        )

    def test_error_message_must_be_string(self):
        with pytest.raises(ValidationError):
            MonitoringResult(
                device_id=1,
                checked_at=NOW,
                status="offline",
                error_message=404,  # type: ignore[arg-type]
            )


class TestDeviceArchivedAt:
    def test_defaults_to_active(self):
        device = Device(name="n", address="a")
        assert device.archived_at is None
        assert device.is_archived is False

    def test_archived_device(self):
        device = Device(name="n", address="a", archived_at=NOW)
        assert device.is_archived is True

    def test_archived_at_normalized_to_utc(self):
        tz = timezone(timedelta(hours=8))
        device = Device(name="n", address="a", archived_at=datetime(2026, 12, 18, 20, 0, tzinfo=tz))
        assert device.archived_at == NOW
        assert device.archived_at.utcoffset() == timedelta(0)

    def test_naive_archived_at_rejected(self):
        with pytest.raises(ValidationError):
            Device(name="n", address="a", archived_at=datetime(2026, 1, 1))

    def test_non_datetime_archived_at_rejected(self):
        with pytest.raises(ValidationError):
            Device(name="n", address="a", archived_at="2026-01-01")  # type: ignore[arg-type]
