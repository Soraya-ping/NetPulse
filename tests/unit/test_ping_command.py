"""Tests for building the ping command line (no process is ever started)."""

import pytest

from netpulse.checks.ping import (
    DEFAULT_ATTEMPTS,
    DEFAULT_TIMEOUT_SECONDS,
    PingPlatform,
    build_ping_command,
    detect_platform,
    validate_ping_settings,
)
from netpulse.core.errors import PingExecutionError, ValidationError


class TestWindowsCommand:
    def test_default_settings(self):
        command = build_ping_command("192.168.1.1", platform="win32")
        assert command == ["ping", "-n", "4", "-w", "2000", "192.168.1.1"]

    def test_timeout_is_converted_to_milliseconds(self):
        command = build_ping_command("10.0.0.1", attempts=2, timeout_seconds=5, platform="win32")
        assert command == ["ping", "-n", "2", "-w", "5000", "10.0.0.1"]


class TestLinuxCommand:
    def test_default_settings(self):
        command = build_ping_command("192.168.1.1", platform="linux")
        assert command == ["ping", "-c", "4", "-W", "2", "192.168.1.1"]

    def test_timeout_stays_in_seconds(self):
        command = build_ping_command("10.0.0.1", attempts=3, timeout_seconds=7, platform="linux")
        assert command == ["ping", "-c", "3", "-W", "7", "10.0.0.1"]


class TestCommandSafety:
    @pytest.mark.parametrize("platform", ["win32", "linux"])
    def test_command_is_a_list_of_strings(self, platform):
        command = build_ping_command("8.8.8.8", platform=platform)
        assert isinstance(command, list)
        assert all(isinstance(part, str) for part in command)

    @pytest.mark.parametrize("platform", ["win32", "linux"])
    @pytest.mark.parametrize(
        "bad_ip", ["1.1.1.1; calc", "-n", "example.com", "1.1.1.1 -t", "", "$(whoami)", "0.0.0.0"]
    )
    def test_only_literal_ipv4_addresses_are_accepted(self, platform, bad_ip):
        with pytest.raises(ValidationError):
            build_ping_command(bad_ip, platform=platform)

    def test_target_is_always_the_last_argument(self):
        assert build_ping_command("8.8.8.8", platform="linux")[-1] == "8.8.8.8"
        assert build_ping_command("8.8.8.8", platform="win32")[-1] == "8.8.8.8"


class TestSettingsValidation:
    @pytest.mark.parametrize("attempts", [1, 4, 10])
    def test_accepts_attempts_in_range(self, attempts):
        validate_ping_settings(attempts, DEFAULT_TIMEOUT_SECONDS)

    @pytest.mark.parametrize("timeout", [1, 2, 30])
    def test_accepts_timeout_in_range(self, timeout):
        validate_ping_settings(DEFAULT_ATTEMPTS, timeout)

    @pytest.mark.parametrize("attempts", [0, -1, 11, True, "4", 2.5, None])
    def test_rejects_bad_attempts(self, attempts):
        with pytest.raises(ValidationError, match="attempts"):
            validate_ping_settings(attempts, 2)  # type: ignore[arg-type]

    @pytest.mark.parametrize("timeout", [0, -3, 31, True, "2", 1.5, None])
    def test_rejects_bad_timeout(self, timeout):
        with pytest.raises(ValidationError, match="timeout_seconds"):
            validate_ping_settings(4, timeout)  # type: ignore[arg-type]

    def test_build_command_validates_settings(self):
        with pytest.raises(ValidationError):
            build_ping_command("8.8.8.8", attempts=0, platform="linux")


class TestPlatformDetection:
    @pytest.mark.parametrize("name", ["win32", "windows", "win64"])
    def test_windows_names(self, name):
        assert detect_platform(name) is PingPlatform.WINDOWS

    @pytest.mark.parametrize("name", ["linux", "linux2"])
    def test_linux_names(self, name):
        assert detect_platform(name) is PingPlatform.LINUX

    @pytest.mark.parametrize("name", ["darwin", "freebsd", "cygwin", ""])
    def test_unsupported_platforms_raise(self, name):
        with pytest.raises(PingExecutionError, match="Unsupported"):
            detect_platform(name)

    def test_defaults_to_current_platform(self, monkeypatch):
        monkeypatch.setattr("netpulse.checks.ping.sys.platform", "win32")
        assert detect_platform() is PingPlatform.WINDOWS
        monkeypatch.setattr("netpulse.checks.ping.sys.platform", "linux")
        assert detect_platform() is PingPlatform.LINUX
