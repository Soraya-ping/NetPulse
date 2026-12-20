"""Building, running and reading the operating system's ``ping`` command.

Design notes:

* The command is always a *list* of arguments and is never run through a
  shell, so a target can never be interpreted as shell syntax.
* Output is read in a language-independent way. Windows prints different words
  in different display languages, and its exit code and summary lines can be
  misleading (a router answering "Destination host unreachable" still counts as
  "Received" in the summary). So we count only real echo-reply lines (those
  containing ``TTL=``) and work out packet loss ourselves.
* The ping summary's Minimum/Maximum/Average lines are never used. Windows
  rounds them to whole milliseconds, so they are not exact measurements.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from statistics import fmean
from typing import Any

from netpulse.checks.target import validate_ipv4
from netpulse.core.errors import (
    PingExecutionError,
    PingNotFoundError,
    PingTimeoutError,
    ValidationError,
)

DEFAULT_ATTEMPTS = 4
MIN_ATTEMPTS = 1
MAX_ATTEMPTS = 10

DEFAULT_TIMEOUT_SECONDS = 2
MIN_TIMEOUT_SECONDS = 1
MAX_TIMEOUT_SECONDS = 30

# A reply line contains "TTL=<number>" (Linux prints it in lower case).
_REPLY_PATTERN = re.compile(r"\bttl\s*=\s*\d+", re.IGNORECASE)
# "time=12ms", "time<1ms", "time=0.034 ms". Some Windows languages print "<1m".
_TIME_PATTERN = re.compile(r"([=<])\s*(\d+(?:[.,]\d+)?)\s*ms?(?![A-Za-z])", re.IGNORECASE)
_EXCERPT_LENGTH = 200


class PingPlatform(StrEnum):
    """Operating systems whose ping syntax we know."""

    WINDOWS = "windows"
    LINUX = "linux"


@dataclass(frozen=True, slots=True)
class PingReport:
    """What one ping run measured.

    ``latency_ms`` is the exact average, set only if every reply gave an exact
    time. If any reply was reported as "less than 1 ms" the exact average is
    unknown and ``latency_below_ms`` holds a value the average is below.
    Both are ``None`` when there were no replies or a reply had no time.
    """

    attempts: int
    replies_received: int
    latency_ms: float | None = None
    latency_below_ms: float | None = None

    @property
    def packet_loss_percent(self) -> float:
        """Share of attempts that got no reply, calculated from our own count."""
        lost = self.attempts - self.replies_received
        return round(lost / self.attempts * 100.0, 2)


def detect_platform(platform: str | None = None) -> PingPlatform:
    """Map ``sys.platform`` (or a given name) to a supported platform."""
    name = sys.platform if platform is None else platform
    if name.startswith("win"):
        return PingPlatform.WINDOWS
    if name.startswith("linux"):
        return PingPlatform.LINUX
    raise PingExecutionError(
        f"Unsupported operating system {name!r}: only Windows and Linux are supported"
    )


def _check_int_setting(value: object, name: str, minimum: int, maximum: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(f"{name} must be a whole number, got {value!r}")
    if not minimum <= value <= maximum:
        raise ValidationError(f"{name} must be between {minimum} and {maximum}, got {value}")


def validate_ping_settings(attempts: int, timeout_seconds: int) -> None:
    """Raise ValidationError if the attempts or timeout are out of range."""
    _check_int_setting(attempts, "attempts", MIN_ATTEMPTS, MAX_ATTEMPTS)
    _check_int_setting(timeout_seconds, "timeout_seconds", MIN_TIMEOUT_SECONDS, MAX_TIMEOUT_SECONDS)


def build_ping_command(
    ip_address: str,
    *,
    attempts: int = DEFAULT_ATTEMPTS,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    platform: str | None = None,
) -> list[str]:
    """Return the ping command as a list of arguments for the given platform.

    * Windows: ``ping -n <attempts> -w <timeout in milliseconds> <ip>``
    * Linux:   ``ping -c <attempts> -W <timeout in seconds> <ip>``

    ``ip_address`` must be a literal IPv4 address (hostnames are resolved
    earlier), which also guarantees it cannot be mistaken for an option.
    """
    validate_ping_settings(attempts, timeout_seconds)
    ip = validate_ipv4(ip_address)
    if detect_platform(platform) is PingPlatform.WINDOWS:
        return ["ping", "-n", str(attempts), "-w", str(timeout_seconds * 1000), ip]
    return ["ping", "-c", str(attempts), "-W", str(timeout_seconds), ip]


def _has_statistics_line(output: str) -> bool:
    """True if the output has a statistics line (a line with a % and 2+ numbers).

    Works in any display language because it looks only at digits and ``%``.
    Its presence means ping ran to the end and reported its totals.
    """
    return any("%" in line and len(re.findall(r"\d+", line)) >= 2 for line in output.splitlines())


def _excerpt(output: str) -> str:
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    if not lines:
        return "ping produced no output"
    text = " | ".join(lines)
    return text if len(text) <= _EXCERPT_LENGTH else text[:_EXCERPT_LENGTH] + "..."


def parse_ping_output(output: str, *, attempts: int) -> PingReport:
    """Read ping's text output into a :class:`PingReport`.

    Raises :class:`PingExecutionError` if the output cannot be trusted: no
    replies *and* no statistics (ping failed before finishing, e.g. "General
    failure" or "Network is unreachable"), or more replies than attempts.
    """
    exact_times: list[float] = []
    bounds: list[float] = []
    replies = 0
    replies_without_time = 0

    for line in output.splitlines():
        if not _REPLY_PATTERN.search(line) or "DUP!" in line:
            continue
        replies += 1
        match = _TIME_PATTERN.search(line)
        if match is None:
            replies_without_time += 1
            continue
        value = float(match.group(2).replace(",", "."))
        if match.group(1) == "<":
            if value <= 0:
                replies_without_time += 1
            else:
                bounds.append(value)
        else:
            exact_times.append(value)

    if replies > attempts:
        raise PingExecutionError(
            f"Ping reported {replies} replies for {attempts} attempts: {_excerpt(output)}"
        )
    if replies == 0 and not _has_statistics_line(output):
        raise PingExecutionError(f"Ping did not complete normally: {_excerpt(output)}")

    latency_ms: float | None = None
    latency_below_ms: float | None = None
    if replies > 0 and replies_without_time == 0:
        if bounds:
            # Each "<N ms" reply counts as N, so the true average is strictly below this.
            latency_below_ms = round(fmean(exact_times + bounds), 3)
        else:
            latency_ms = round(fmean(exact_times), 3)

    return PingReport(
        attempts=attempts,
        replies_received=replies,
        latency_ms=latency_ms,
        latency_below_ms=latency_below_ms,
    )


def _decode(data: bytes | str | None) -> str:
    if data is None:
        return ""
    if isinstance(data, str):
        return data
    return data.decode("utf-8", errors="replace")


def run_ping(
    ip_address: str,
    *,
    attempts: int = DEFAULT_ATTEMPTS,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    platform: str | None = None,
    runner: Callable[..., Any] = subprocess.run,
) -> PingReport:
    """Run ping against an IPv4 address and return what it measured.

    ``platform`` and ``runner`` exist so tests can simulate other operating
    systems and fake the subprocess call.

    Raises PingNotFoundError, PingTimeoutError or PingExecutionError when the
    ping could not be carried out. A ping that ran but got no replies is *not*
    an error: it returns a report with ``replies_received == 0``.
    """
    ping_platform = detect_platform(platform)
    command = build_ping_command(
        ip_address, attempts=attempts, timeout_seconds=timeout_seconds, platform=ping_platform
    )
    # Safety net only: ping stops by itself; this catches a hung process.
    guard_seconds = attempts * (timeout_seconds + 1) + 5

    kwargs: dict[str, Any] = {
        "capture_output": True,
        "stdin": subprocess.DEVNULL,
        "timeout": guard_seconds,
        "check": False,
    }
    if ping_platform is PingPlatform.WINDOWS:
        no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # only exists on Windows
        if no_window:
            kwargs["creationflags"] = no_window
    else:
        kwargs["env"] = {**os.environ, "LC_ALL": "C"}

    try:
        completed = runner(command, **kwargs)
    except FileNotFoundError as exc:
        raise PingNotFoundError(
            "The 'ping' program was not found on this computer, so the check could not run"
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise PingTimeoutError(
            f"The ping process did not finish within {guard_seconds} seconds and was stopped"
        ) from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise PingExecutionError(f"Could not run the ping program: {exc}") from exc

    output = _decode(completed.stdout) + "\n" + _decode(completed.stderr)
    return parse_ping_output(output, attempts=attempts)
