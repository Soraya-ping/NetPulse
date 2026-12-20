"""Tests for run_ping with a fake subprocess runner. No real process is started."""

import inspect
import subprocess
from pathlib import Path

import pytest

import netpulse.checks as checks_package
from netpulse.checks.ping import run_ping
from netpulse.core.errors import (
    CheckError,
    PingExecutionError,
    PingNotFoundError,
    PingTimeoutError,
    ValidationError,
)

WINDOWS_OK = (
    b"Pinging 127.0.0.1 with 32 bytes of data:\r\n"
    b"Reply from 127.0.0.1: bytes=32 time<1ms TTL=128\r\n"
    b"Reply from 127.0.0.1: bytes=32 time<1ms TTL=128\r\n"
    b"\r\nPing statistics for 127.0.0.1:\r\n"
    b"    Packets: Sent = 2, Received = 2, Lost = 0 (0% loss),\r\n"
)
WINDOWS_NO_REPLY = (
    b"Pinging 192.0.2.1 with 32 bytes of data:\r\n"
    b"Request timed out.\r\nRequest timed out.\r\n"
    b"\r\nPing statistics for 192.0.2.1:\r\n"
    b"    Packets: Sent = 2, Received = 0, Lost = 2 (100% loss).\r\n"
)
LINUX_OK = (
    b"PING 8.8.8.8 (8.8.8.8) 56(84) bytes of data.\n"
    b"64 bytes from 8.8.8.8: icmp_seq=1 ttl=117 time=12.0 ms\n"
    b"64 bytes from 8.8.8.8: icmp_seq=2 ttl=117 time=14.0 ms\n"
    b"\n--- 8.8.8.8 ping statistics ---\n"
    b"2 packets transmitted, 2 received, 0% packet loss, time 1001ms\n"
)


class FakeRunner:
    """Stands in for subprocess.run and records how it was called."""

    def __init__(self, stdout=b"", stderr=b"", returncode=0, error=None):
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode
        self.error = error
        self.calls = []

    def __call__(self, command, **kwargs):
        self.calls.append((command, kwargs))
        if self.error is not None:
            raise self.error
        return subprocess.CompletedProcess(command, self.returncode, self.stdout, self.stderr)


class TestSuccessfulRuns:
    def test_windows_success_is_reported(self):
        runner = FakeRunner(stdout=WINDOWS_OK)
        report = run_ping("127.0.0.1", attempts=2, platform="win32", runner=runner)
        assert report.replies_received == 2
        assert report.packet_loss_percent == 0.0
        assert report.latency_ms is None
        assert report.latency_below_ms == 1.0

    def test_linux_success_is_reported(self):
        runner = FakeRunner(stdout=LINUX_OK)
        report = run_ping("8.8.8.8", attempts=2, platform="linux", runner=runner)
        assert report.replies_received == 2
        assert report.latency_ms == 13.0

    def test_text_output_is_also_accepted(self):
        runner = FakeRunner(stdout=LINUX_OK.decode())
        assert (
            run_ping("8.8.8.8", attempts=2, platform="linux", runner=runner).replies_received == 2
        )


class TestFailedPings:
    def test_no_reply_is_a_report_not_an_error(self):
        runner = FakeRunner(stdout=WINDOWS_NO_REPLY, returncode=1)
        report = run_ping("192.0.2.1", attempts=2, platform="win32", runner=runner)
        assert report.replies_received == 0
        assert report.packet_loss_percent == 100.0

    def test_error_text_on_stderr_is_used(self):
        runner = FakeRunner(stderr=b"ping: connect: Network is unreachable\n", returncode=2)
        with pytest.raises(PingExecutionError, match="Network is unreachable"):
            run_ping("8.8.8.8", platform="linux", runner=runner)

    def test_undecodable_bytes_do_not_crash(self):
        noisy = b"\xff\xfe\x80 garbage \x81\n" + LINUX_OK
        report = run_ping("8.8.8.8", attempts=2, platform="linux", runner=FakeRunner(stdout=noisy))
        assert report.replies_received == 2


class TestSubprocessErrors:
    def test_missing_ping_program(self):
        runner = FakeRunner(error=FileNotFoundError(2, "No such file or directory"))
        with pytest.raises(PingNotFoundError, match="not found"):
            run_ping("8.8.8.8", platform="linux", runner=runner)

    def test_hung_process_raises_timeout_error(self):
        runner = FakeRunner(error=subprocess.TimeoutExpired(cmd="ping", timeout=17))
        with pytest.raises(PingTimeoutError, match="did not finish"):
            run_ping("8.8.8.8", platform="linux", runner=runner)

    def test_timeout_error_is_a_ping_execution_error(self):
        assert issubclass(PingTimeoutError, PingExecutionError)

    @pytest.mark.parametrize(
        "error",
        [PermissionError("denied"), OSError("boom"), subprocess.SubprocessError("odd")],
    )
    def test_unexpected_subprocess_errors_are_wrapped(self, error):
        with pytest.raises(PingExecutionError):
            run_ping("8.8.8.8", platform="linux", runner=FakeRunner(error=error))

    def test_original_exception_is_kept_as_cause(self):
        original = OSError("boom")
        with pytest.raises(PingExecutionError) as info:
            run_ping("8.8.8.8", platform="linux", runner=FakeRunner(error=original))
        assert info.value.__cause__ is original

    def test_unsupported_platform_never_starts_a_process(self):
        runner = FakeRunner(stdout=LINUX_OK)
        with pytest.raises(PingExecutionError, match="Unsupported"):
            run_ping("8.8.8.8", platform="darwin", runner=runner)
        assert runner.calls == []

    def test_check_errors_are_not_validation_errors(self):
        for error_type in (PingNotFoundError, PingExecutionError, PingTimeoutError):
            assert issubclass(error_type, CheckError)
            assert not issubclass(error_type, ValidationError)


class TestHowTheProcessIsStarted:
    def test_invalid_ip_never_starts_a_process(self):
        runner = FakeRunner(stdout=LINUX_OK)
        with pytest.raises(ValidationError):
            run_ping("not-an-ip; rm -rf /", platform="linux", runner=runner)
        assert runner.calls == []

    def test_command_is_a_list_and_no_shell_is_used(self):
        runner = FakeRunner(stdout=LINUX_OK)
        run_ping("8.8.8.8", attempts=2, platform="linux", runner=runner)
        command, kwargs = runner.calls[0]
        assert command == ["ping", "-c", "2", "-W", "2", "8.8.8.8"]
        assert not kwargs.get("shell", False)

    def test_output_is_captured_and_stdin_closed(self):
        runner = FakeRunner(stdout=LINUX_OK)
        run_ping("8.8.8.8", attempts=2, platform="linux", runner=runner)
        _, kwargs = runner.calls[0]
        assert kwargs["capture_output"] is True
        assert kwargs["stdin"] is subprocess.DEVNULL
        assert kwargs["check"] is False

    def test_safety_timeout_covers_all_attempts(self):
        runner = FakeRunner(stdout=LINUX_OK)
        run_ping("8.8.8.8", attempts=2, timeout_seconds=3, platform="linux", runner=runner)
        _, kwargs = runner.calls[0]
        assert kwargs["timeout"] == 2 * (3 + 1) + 5

    def test_linux_runs_with_the_plain_c_locale(self):
        runner = FakeRunner(stdout=LINUX_OK)
        run_ping("8.8.8.8", attempts=2, platform="linux", runner=runner)
        _, kwargs = runner.calls[0]
        assert kwargs["env"]["LC_ALL"] == "C"
        assert "creationflags" not in kwargs

    def test_windows_hides_the_console_window(self, monkeypatch):
        monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
        runner = FakeRunner(stdout=WINDOWS_OK)
        run_ping("127.0.0.1", attempts=2, platform="win32", runner=runner)
        command, kwargs = runner.calls[0]
        assert command == ["ping", "-n", "2", "-w", "2000", "127.0.0.1"]
        assert kwargs["creationflags"] == 0x08000000
        assert "env" not in kwargs

    def test_windows_without_the_flag_still_works(self, monkeypatch):
        monkeypatch.delattr(subprocess, "CREATE_NO_WINDOW", raising=False)
        runner = FakeRunner(stdout=WINDOWS_OK)
        run_ping("127.0.0.1", attempts=2, platform="win32", runner=runner)
        assert "creationflags" not in runner.calls[0][1]

    def test_default_runner_is_the_real_subprocess_run(self):
        assert inspect.signature(run_ping).parameters["runner"].default is subprocess.run


def test_source_code_never_enables_shell_mode():
    package_dir = Path(checks_package.__file__).parent
    for source_file in package_dir.glob("*.py"):
        assert "shell=True" not in source_file.read_text(encoding="utf-8"), source_file.name
