"""Tests for netpulse.core.connectivity.ConnectivityResult."""

import dataclasses
import subprocess
import sys
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

import netpulse
from netpulse.core import ConnectivityResult, DeviceStatus, FailureKind, ValidationError

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


def online(**overrides):
    values = {
        "target": "example.com",
        "status": DeviceStatus.ONLINE,
        "checked_at": NOW,
        "resolved_ip": "93.184.216.34",
        "latency_ms": 12.5,
        "packet_loss_percent": 0.0,
    }
    values.update(overrides)
    return ConnectivityResult(**values)


def offline(**overrides):
    values = {
        "target": "192.0.2.1",
        "status": DeviceStatus.OFFLINE,
        "checked_at": NOW,
        "resolved_ip": "192.0.2.1",
        "packet_loss_percent": 100.0,
        "failure_kind": FailureKind.NO_REPLY,
        "error_message": "No ping reply received",
    }
    values.update(overrides)
    return ConnectivityResult(**values)


def unknown(**overrides):
    values = {
        "target": "nope.invalid",
        "status": DeviceStatus.UNKNOWN,
        "checked_at": NOW,
        "failure_kind": FailureKind.DNS_FAILURE,
        "error_message": "Could not resolve hostname",
    }
    values.update(overrides)
    return ConnectivityResult(**values)


class TestValidResults:
    def test_online(self):
        result = online()
        assert result.status is DeviceStatus.ONLINE
        assert result.target == "example.com"
        assert result.resolved_ip == "93.184.216.34"
        assert result.latency_ms == 12.5
        assert result.packet_loss_percent == 0.0
        assert result.failure_kind is None
        assert result.error_message is None

    def test_online_with_sub_millisecond_latency(self):
        result = online(latency_ms=None, latency_below_ms=1.0)
        assert result.latency_ms is None
        assert result.latency_below_ms == 1.0

    def test_online_without_any_latency_is_allowed(self):
        assert online(latency_ms=None).latency_ms is None

    def test_degraded(self):
        result = online(status=DeviceStatus.DEGRADED, packet_loss_percent=25.0)
        assert result.status is DeviceStatus.DEGRADED

    def test_offline(self):
        result = offline()
        assert result.status is DeviceStatus.OFFLINE
        assert result.packet_loss_percent == 100.0
        assert result.latency_ms is None

    def test_unknown_after_dns_failure_has_no_measurements(self):
        result = unknown()
        assert result.resolved_ip is None
        assert result.packet_loss_percent is None
        assert result.latency_ms is None

    @pytest.mark.parametrize(
        "kind", [FailureKind.PING_NOT_FOUND, FailureKind.PING_TIMEOUT, FailureKind.PING_ERROR]
    )
    def test_unknown_for_ping_problems_keeps_the_resolved_ip(self, kind):
        result = unknown(failure_kind=kind, resolved_ip="10.0.0.1")
        assert result.resolved_ip == "10.0.0.1"
        assert result.failure_kind is kind

    def test_status_and_failure_can_be_given_as_strings(self):
        result = offline(status="offline", failure_kind="no_reply")
        assert result.status is DeviceStatus.OFFLINE
        assert result.failure_kind is FailureKind.NO_REPLY

    def test_target_is_trimmed_but_case_is_kept(self):
        assert online(target="  Example.COM ").target == "Example.COM"

    def test_message_is_trimmed(self):
        assert unknown(error_message="  oops ").error_message == "oops"

    def test_integers_become_floats(self):
        result = online(latency_ms=12, packet_loss_percent=0)
        assert isinstance(result.latency_ms, float)
        assert isinstance(result.packet_loss_percent, float)


class TestTimestamps:
    def test_other_timezones_are_converted_to_utc(self):
        plus_eight = timezone(timedelta(hours=8))
        result = online(checked_at=datetime(2026, 1, 15, 20, 0, tzinfo=plus_eight))
        assert result.checked_at == NOW
        assert result.checked_at.utcoffset() == timedelta(0)

    def test_naive_datetime_is_rejected(self):
        with pytest.raises(ValidationError, match="timezone-aware"):
            online(checked_at=datetime(2026, 1, 15, 12, 0))

    @pytest.mark.parametrize("value", ["2026-01-15", None, 1_700_000_000])
    def test_non_datetime_is_rejected(self, value):
        with pytest.raises(ValidationError, match="datetime"):
            online(checked_at=value)


class TestFieldValidation:
    @pytest.mark.parametrize("target", ["", "   ", None, 5])
    def test_bad_target(self, target):
        with pytest.raises(ValidationError, match="target"):
            online(target=target)

    def test_bad_status(self):
        with pytest.raises(ValidationError, match="status"):
            online(status="sleeping")

    def test_bad_failure_kind(self):
        with pytest.raises(ValidationError, match="failure kind"):
            unknown(failure_kind="exploded")

    @pytest.mark.parametrize("ip", ["999.1.1.1", "example.com", "::1", 5, ""])
    def test_bad_resolved_ip(self, ip):
        with pytest.raises(ValidationError, match="resolved_ip"):
            online(resolved_ip=ip)

    @pytest.mark.parametrize("latency", [-1.0, float("nan"), float("inf"), True, "5", 10**400])
    def test_bad_latency(self, latency):
        with pytest.raises(ValidationError, match="latency_ms"):
            online(latency_ms=latency)

    @pytest.mark.parametrize("bound", [0, -1.0, float("nan"), True, "1"])
    def test_bad_latency_bound(self, bound):
        with pytest.raises(ValidationError, match="latency_below_ms"):
            online(latency_ms=None, latency_below_ms=bound)

    @pytest.mark.parametrize("loss", [-0.1, 100.1, float("nan"), True, "0"])
    def test_bad_packet_loss(self, loss):
        with pytest.raises(ValidationError, match="packet_loss_percent"):
            online(packet_loss_percent=loss)

    @pytest.mark.parametrize("message", ["", "   ", 5])
    def test_bad_error_message(self, message):
        with pytest.raises(ValidationError, match="error_message"):
            unknown(error_message=message)


class TestImpossibleCombinations:
    def test_exact_latency_and_upper_bound_cannot_both_be_set(self):
        with pytest.raises(ValidationError, match="cannot both"):
            online(latency_ms=1.0, latency_below_ms=1.0)

    def test_online_requires_zero_loss(self):
        with pytest.raises(ValidationError, match="0% packet loss"):
            online(packet_loss_percent=25.0)

    @pytest.mark.parametrize("loss", [0.0, 100.0])
    def test_degraded_requires_loss_strictly_between_0_and_100(self, loss):
        with pytest.raises(ValidationError, match="between 0% and 100%"):
            online(status=DeviceStatus.DEGRADED, packet_loss_percent=loss)

    def test_online_requires_measured_loss(self):
        with pytest.raises(ValidationError, match="packet loss"):
            online(packet_loss_percent=None)

    def test_online_requires_resolved_ip(self):
        with pytest.raises(ValidationError, match="IP address"):
            online(resolved_ip=None)

    def test_online_cannot_carry_an_error(self):
        with pytest.raises(ValidationError, match="must not have"):
            online(error_message="oops")
        with pytest.raises(ValidationError, match="must not have"):
            online(failure_kind=FailureKind.PING_ERROR)

    def test_offline_cannot_have_latency(self):
        with pytest.raises(ValidationError, match="cannot have a latency"):
            offline(latency_ms=5.0)
        with pytest.raises(ValidationError, match="cannot have a latency"):
            offline(latency_below_ms=1.0)

    def test_offline_needs_a_message(self):
        with pytest.raises(ValidationError, match="error message"):
            offline(error_message=None)

    def test_offline_needs_no_reply_failure_kind(self):
        with pytest.raises(ValidationError, match="no_reply"):
            offline(failure_kind=FailureKind.PING_ERROR)

    def test_offline_needs_full_loss(self):
        with pytest.raises(ValidationError, match="100%"):
            offline(packet_loss_percent=50.0)
        with pytest.raises(ValidationError, match="100%"):
            offline(packet_loss_percent=None)

    def test_offline_needs_the_pinged_ip(self):
        with pytest.raises(ValidationError, match="IP address"):
            offline(resolved_ip=None)

    def test_unknown_cannot_claim_no_reply(self):
        with pytest.raises(ValidationError, match="other than 'no_reply'"):
            unknown(failure_kind=FailureKind.NO_REPLY)

    def test_unknown_needs_a_failure_kind(self):
        with pytest.raises(ValidationError, match="failure kind"):
            unknown(failure_kind=None)

    def test_unknown_needs_a_message(self):
        with pytest.raises(ValidationError, match="error message"):
            unknown(error_message=None)

    def test_unknown_cannot_invent_packet_loss(self):
        with pytest.raises(ValidationError, match="packet loss"):
            unknown(packet_loss_percent=100.0)

    def test_unknown_cannot_have_latency(self):
        with pytest.raises(ValidationError, match="latency"):
            unknown(latency_ms=5.0)

    def test_dns_failure_cannot_have_a_resolved_ip(self):
        with pytest.raises(ValidationError, match="DNS failure"):
            unknown(resolved_ip="10.0.0.1")

    def test_ping_failure_needs_the_resolved_ip(self):
        with pytest.raises(ValidationError, match="resolved IP"):
            unknown(failure_kind=FailureKind.PING_NOT_FOUND, resolved_ip=None)


class TestImmutability:
    def test_result_is_frozen(self):
        result = online()
        with pytest.raises(dataclasses.FrozenInstanceError):
            result.status = DeviceStatus.OFFLINE  # type: ignore[misc]

    def test_equal_results_compare_equal(self):
        assert online() == online()
        assert online() != online(latency_ms=99.0)


def test_core_package_does_not_import_the_checks_package():
    """Layering rule: core must stay independent of checks."""
    source_dir = Path(netpulse.__file__).parent.parent
    code = "import sys, netpulse.core; sys.exit(1 if 'netpulse.checks' in sys.modules else 0)"
    completed = subprocess.run(
        [sys.executable, "-c", code],
        env={"PYTHONPATH": str(source_dir), "PATH": ""},
        check=False,
    )
    assert completed.returncode == 0
