"""Tests for ConnectivityChecker. Fake resolver/pinger: no DNS, no ping, no internet."""

import functools
import subprocess
from datetime import UTC, datetime

import pytest

from netpulse.checks import ConnectivityChecker, PingReport, run_ping
from netpulse.core import DeviceStatus, FailureKind
from netpulse.core.errors import (
    DnsResolutionError,
    PingExecutionError,
    PingNotFoundError,
    PingTimeoutError,
    ValidationError,
)

FIXED_TIME = datetime(2026, 3, 1, 9, 30, tzinfo=UTC)

WINDOWS_SUCCESS_REAL = (
    "Pinging 127.0.0.1 with 32 bytes of data:\n"
    + "Reply from 127.0.0.1: bytes=32 time<1ms TTL=128\n" * 4
    + "Ping statistics for 127.0.0.1:\n"
    "Packets: Sent = 4, Received = 4, Lost = 0 (0% loss),\n"
    "Minimum = 0ms, Maximum = 0ms, Average = 0ms\n"
)
WINDOWS_TIMEOUT_REAL = (
    "Pinging 192.0.2.1 with 32 bytes of data:\n"
    "Request timed out.\nRequest timed out.\n"
    "Ping statistics for 192.0.2.1:\n"
    "Packets: Sent = 2, Received = 0, Lost = 2 (100% loss).\n"
)


class FakeResolver:
    def __init__(self, ip="93.184.216.34", error=None):
        self.ip = ip
        self.error = error
        self.calls = []

    def __call__(self, hostname):
        self.calls.append(hostname)
        if self.error is not None:
            raise self.error
        return self.ip


class FakePinger:
    def __init__(self, report=None, error=None):
        self.report = report
        self.error = error
        self.calls = []

    def __call__(self, ip_address, *, attempts, timeout_seconds):
        self.calls.append((ip_address, attempts, timeout_seconds))
        if self.error is not None:
            raise self.error
        return self.report


def make_checker(resolver=None, pinger=None, **settings):
    return ConnectivityChecker(
        resolver=resolver or FakeResolver(),
        pinger=pinger or FakePinger(PingReport(4, 4, latency_ms=10.0)),
        clock=lambda: FIXED_TIME,
        **settings,
    )


class TestOnline:
    def test_ip_target_is_pinged_without_dns(self):
        resolver = FakeResolver()
        pinger = FakePinger(PingReport(4, 4, latency_ms=10.0))
        result = make_checker(resolver, pinger).check("8.8.8.8")
        assert result.status is DeviceStatus.ONLINE
        assert result.target == "8.8.8.8"
        assert result.resolved_ip == "8.8.8.8"
        assert result.latency_ms == 10.0
        assert result.packet_loss_percent == 0.0
        assert result.failure_kind is None
        assert result.error_message is None
        assert resolver.calls == []
        assert pinger.calls == [("8.8.8.8", 4, 2)]

    def test_hostname_is_resolved_and_original_target_kept(self):
        resolver = FakeResolver("10.0.0.7")
        pinger = FakePinger(PingReport(4, 4, latency_ms=3.0))
        result = make_checker(resolver, pinger).check("  Router.Local ")
        assert result.target == "Router.Local"
        assert result.resolved_ip == "10.0.0.7"
        assert resolver.calls == ["Router.Local"]
        assert pinger.calls[0][0] == "10.0.0.7"

    def test_sub_millisecond_latency_is_kept_honest(self):
        pinger = FakePinger(PingReport(4, 4, latency_below_ms=1.0))
        result = make_checker(pinger=pinger).check("127.0.0.1")
        assert result.status is DeviceStatus.ONLINE
        assert result.latency_ms is None
        assert result.latency_below_ms == 1.0

    def test_timestamp_comes_from_the_clock(self):
        assert make_checker().check("8.8.8.8").checked_at == FIXED_TIME

    def test_default_clock_gives_utc_aware_time(self):
        checker = ConnectivityChecker(
            pinger=FakePinger(PingReport(4, 4, latency_ms=1.0)), resolver=FakeResolver()
        )
        before = datetime.now(UTC)
        result = checker.check("8.8.8.8")
        assert before <= result.checked_at <= datetime.now(UTC)


class TestDegraded:
    def test_some_replies_lost(self):
        pinger = FakePinger(PingReport(4, 3, latency_ms=20.0))
        result = make_checker(pinger=pinger).check("8.8.8.8")
        assert result.status is DeviceStatus.DEGRADED
        assert result.packet_loss_percent == 25.0
        assert result.latency_ms == 20.0
        assert result.failure_kind is None

    def test_one_reply_out_of_many_is_still_degraded_not_offline(self):
        pinger = FakePinger(PingReport(10, 1, latency_ms=20.0))
        assert make_checker(pinger=pinger).check("8.8.8.8").status is DeviceStatus.DEGRADED


class TestOffline:
    def test_no_replies_is_offline_with_full_loss(self):
        pinger = FakePinger(PingReport(4, 0))
        result = make_checker(pinger=pinger).check("192.0.2.1")
        assert result.status is DeviceStatus.OFFLINE
        assert result.packet_loss_percent == 100.0
        assert result.latency_ms is None
        assert result.latency_below_ms is None
        assert result.failure_kind is FailureKind.NO_REPLY
        assert result.resolved_ip == "192.0.2.1"

    def test_message_does_not_claim_the_device_is_powered_off(self):
        result = make_checker(pinger=FakePinger(PingReport(4, 0))).check("192.0.2.1")
        message = result.error_message
        assert "No ping reply" in message
        assert "may be blocking ping" in message
        assert "does not prove" in message


class TestUnknown:
    def test_dns_failure(self):
        resolver = FakeResolver(error=DnsResolutionError("lookup failed: not found"))
        pinger = FakePinger(PingReport(4, 4, latency_ms=1.0))
        result = make_checker(resolver, pinger).check("nope.invalid")
        assert result.status is DeviceStatus.UNKNOWN
        assert result.failure_kind is FailureKind.DNS_FAILURE
        assert result.resolved_ip is None
        assert result.packet_loss_percent is None
        assert result.latency_ms is None
        assert "nope.invalid" in result.error_message
        assert "lookup failed" in result.error_message
        assert pinger.calls == []  # never pinged anything

    def test_missing_ping_program(self):
        pinger = FakePinger(error=PingNotFoundError("The 'ping' program was not found"))
        result = make_checker(pinger=pinger).check("8.8.8.8")
        assert result.status is DeviceStatus.UNKNOWN
        assert result.failure_kind is FailureKind.PING_NOT_FOUND
        assert result.resolved_ip == "8.8.8.8"
        assert result.packet_loss_percent is None
        assert "not found" in result.error_message

    def test_hung_ping_process(self):
        pinger = FakePinger(error=PingTimeoutError("did not finish"))
        result = make_checker(pinger=pinger).check("8.8.8.8")
        assert result.status is DeviceStatus.UNKNOWN
        assert result.failure_kind is FailureKind.PING_TIMEOUT

    def test_other_ping_problems(self):
        pinger = FakePinger(error=PingExecutionError("General failure"))
        result = make_checker(pinger=pinger).check("8.8.8.8")
        assert result.status is DeviceStatus.UNKNOWN
        assert result.failure_kind is FailureKind.PING_ERROR
        assert "General failure" in result.error_message

    def test_unknown_is_never_reported_as_offline(self):
        pinger = FakePinger(error=PingExecutionError("General failure"))
        assert make_checker(pinger=pinger).check("8.8.8.8").status is not DeviceStatus.OFFLINE

    def test_programming_bugs_are_not_hidden(self):
        pinger = FakePinger(error=RuntimeError("a bug in a fake"))
        with pytest.raises(RuntimeError):
            make_checker(pinger=pinger).check("8.8.8.8")


class TestInvalidInput:
    @pytest.mark.parametrize("target", ["999.1.1.1", "bad_name!", "-n", "", "0.0.0.0", "::1"])
    def test_invalid_target_raises_and_checks_nothing(self, target):
        resolver = FakeResolver()
        pinger = FakePinger(PingReport(4, 4, latency_ms=1.0))
        with pytest.raises(ValidationError):
            make_checker(resolver, pinger).check(target)
        assert resolver.calls == []
        assert pinger.calls == []

    def test_invalid_input_is_not_a_check_failure(self):
        with pytest.raises(ValidationError) as info:
            make_checker().check("999.1.1.1")
        assert not isinstance(info.value, DnsResolutionError)


class TestSettings:
    def test_settings_are_passed_to_the_pinger(self):
        pinger = FakePinger(PingReport(2, 2, latency_ms=1.0))
        make_checker(pinger=pinger, attempts=2, timeout_seconds=5).check("8.8.8.8")
        assert pinger.calls == [("8.8.8.8", 2, 5)]

    def test_settings_are_readable(self):
        checker = make_checker(attempts=3, timeout_seconds=7)
        assert (checker.attempts, checker.timeout_seconds) == (3, 7)

    @pytest.mark.parametrize(
        "settings", [{"attempts": 0}, {"attempts": 11}, {"timeout_seconds": 0}]
    )
    def test_bad_settings_are_rejected_immediately(self, settings):
        with pytest.raises(ValidationError):
            ConnectivityChecker(**settings)


class TestWithRealParsingAndFakeProcess:
    """The full pipeline, using the project owner's real Windows 11 ping output."""

    @staticmethod
    def checker_with_output(text, attempts):
        def fake_runner(command, **kwargs):
            return subprocess.CompletedProcess(command, 0, text.encode(), b"")

        pinger = functools.partial(run_ping, platform="win32", runner=fake_runner)
        return ConnectivityChecker(
            attempts=attempts, resolver=FakeResolver(), pinger=pinger, clock=lambda: FIXED_TIME
        )

    def test_real_windows_success_output(self):
        result = self.checker_with_output(WINDOWS_SUCCESS_REAL, 4).check("127.0.0.1")
        assert result.status is DeviceStatus.ONLINE
        assert result.packet_loss_percent == 0.0
        assert result.latency_ms is None
        assert result.latency_below_ms == 1.0

    def test_real_windows_timeout_output(self):
        result = self.checker_with_output(WINDOWS_TIMEOUT_REAL, 2).check("192.0.2.1")
        assert result.status is DeviceStatus.OFFLINE
        assert result.packet_loss_percent == 100.0
        assert result.failure_kind is FailureKind.NO_REPLY

    def test_missing_executable_end_to_end(self):
        def runner(command, **kwargs):
            raise FileNotFoundError(2, "not found")

        pinger = functools.partial(run_ping, platform="linux", runner=runner)
        checker = ConnectivityChecker(resolver=FakeResolver(), pinger=pinger)
        result = checker.check("8.8.8.8")
        assert result.status is DeviceStatus.UNKNOWN
        assert result.failure_kind is FailureKind.PING_NOT_FOUND
