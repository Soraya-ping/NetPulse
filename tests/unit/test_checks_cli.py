"""Tests for the manual command line: python -m netpulse.checks <target>."""

from datetime import UTC, datetime

import pytest

from netpulse.checks import PingReport
from netpulse.checks.__main__ import format_result, main
from netpulse.checks.connectivity import ConnectivityChecker
from netpulse.core import ConnectivityResult, DeviceStatus, FailureKind

NOW = datetime(2026, 3, 1, 9, 30, 15, tzinfo=UTC)


def factory_for(report=None, error=None):
    class FakePinger:
        def __call__(self, ip_address, *, attempts, timeout_seconds):
            if error is not None:
                raise error
            return report

    def factory(*, attempts, timeout_seconds):
        return ConnectivityChecker(
            attempts=attempts,
            timeout_seconds=timeout_seconds,
            resolver=lambda hostname: "10.0.0.7",
            pinger=FakePinger(),
            clock=lambda: NOW,
        )

    return factory


def make_result(**overrides):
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


class TestFormatResult:
    def test_online_with_exact_latency(self):
        text = format_result(make_result())
        assert "Status:       ONLINE" in text
        assert "12.5 ms (average)" in text
        assert "Packet loss:  0%" in text
        assert "93.184.216.34" in text
        assert "2026-03-01 09:30:15 UTC" in text

    def test_sub_millisecond_latency_is_not_shown_as_a_number(self):
        text = format_result(make_result(latency_ms=None, latency_below_ms=1.0))
        assert "less than 1 ms" in text
        assert "Latency:      1" not in text
        assert "0 ms" not in text

    def test_unavailable_measurements_say_so(self):
        result = ConnectivityResult(
            target="nope.invalid",
            status=DeviceStatus.UNKNOWN,
            checked_at=NOW,
            failure_kind=FailureKind.DNS_FAILURE,
            error_message="Could not resolve hostname",
        )
        text = format_result(result)
        assert "Resolved IP:  n/a" in text
        assert "Latency:      not measured" in text
        assert "Packet loss:  not measured" in text
        assert "Details:      Could not resolve hostname" in text

    def test_output_is_ascii_only(self):
        assert format_result(make_result(latency_ms=None, latency_below_ms=1.0)).isascii()


class TestMain:
    def test_online_exits_zero(self, capsys):
        code = main(["8.8.8.8"], checker_factory=factory_for(PingReport(4, 4, latency_ms=5.0)))
        assert code == 0
        assert "ONLINE" in capsys.readouterr().out

    def test_degraded_exits_zero(self, capsys):
        code = main(["8.8.8.8"], checker_factory=factory_for(PingReport(4, 2, latency_ms=5.0)))
        assert code == 0
        assert "DEGRADED" in capsys.readouterr().out

    def test_offline_exits_one_and_does_not_claim_power_off(self, capsys):
        code = main(["8.8.8.8"], checker_factory=factory_for(PingReport(4, 0)))
        out = capsys.readouterr().out
        assert code == 1
        assert "OFFLINE" in out
        assert "does not prove" in out

    def test_unknown_exits_three(self, capsys):
        from netpulse.core.errors import PingNotFoundError

        code = main(["8.8.8.8"], checker_factory=factory_for(error=PingNotFoundError("no ping")))
        assert code == 3
        assert "UNKNOWN" in capsys.readouterr().out

    def test_invalid_target_exits_two_with_message_on_stderr(self, capsys):
        code = main(["999.1.1.1"], checker_factory=factory_for(PingReport(4, 4)))
        captured = capsys.readouterr()
        assert code == 2
        assert "Invalid input" in captured.err
        assert captured.out == ""

    def test_invalid_settings_exit_two(self, capsys):
        code = main(["8.8.8.8", "--attempts", "0"])
        assert code == 2
        assert "attempts" in capsys.readouterr().err

    def test_options_are_passed_to_the_checker(self):
        seen = {}

        def factory(*, attempts, timeout_seconds):
            seen.update(attempts=attempts, timeout_seconds=timeout_seconds)
            return factory_for(PingReport(attempts, attempts, latency_ms=1.0))(
                attempts=attempts, timeout_seconds=timeout_seconds
            )

        main(["8.8.8.8", "-n", "3", "-t", "5"], checker_factory=factory)
        assert seen == {"attempts": 3, "timeout_seconds": 5}

    def test_missing_target_is_an_argparse_error(self):
        with pytest.raises(SystemExit) as info:
            main([])
        assert info.value.code == 2
