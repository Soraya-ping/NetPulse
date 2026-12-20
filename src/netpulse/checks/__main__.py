"""Manual connectivity check from the command line.

Usage (PowerShell or any shell)::

    python -m netpulse.checks 8.8.8.8
    python -m netpulse.checks example.com --attempts 2 --timeout 3

Exit codes: 0 = replies received (ONLINE or DEGRADED), 1 = OFFLINE (no reply),
2 = invalid input, 3 = UNKNOWN (the check could not be completed).
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence

from netpulse.checks.connectivity import ConnectivityChecker
from netpulse.checks.ping import DEFAULT_ATTEMPTS, DEFAULT_TIMEOUT_SECONDS
from netpulse.core.connectivity import ConnectivityResult
from netpulse.core.errors import ValidationError
from netpulse.core.models import DeviceStatus

EXIT_REPLIED = 0
EXIT_OFFLINE = 1
EXIT_INVALID_INPUT = 2
EXIT_UNKNOWN = 3


def _describe_latency(result: ConnectivityResult) -> str:
    if result.latency_ms is not None:
        return f"{result.latency_ms:g} ms (average)"
    if result.latency_below_ms is not None:
        return (
            f"less than {result.latency_below_ms:g} ms on average "
            "(ping reported some replies only as '<1 ms')"
        )
    return "not measured"


def format_result(result: ConnectivityResult) -> str:
    """Return a plain-text (ASCII only) description of a result."""
    loss = (
        "not measured" if result.packet_loss_percent is None else f"{result.packet_loss_percent:g}%"
    )
    lines = [
        f"Target:       {result.target}",
        f"Resolved IP:  {result.resolved_ip or 'n/a'}",
        f"Status:       {result.status.value.upper()}",
        f"Latency:      {_describe_latency(result)}",
        f"Packet loss:  {loss}",
        f"Checked at:   {result.checked_at.strftime('%Y-%m-%d %H:%M:%S')} UTC",
    ]
    if result.error_message:
        lines.append(f"Details:      {result.error_message}")
    return "\n".join(lines)


def _exit_code(status: DeviceStatus) -> int:
    if status in (DeviceStatus.ONLINE, DeviceStatus.DEGRADED):
        return EXIT_REPLIED
    if status is DeviceStatus.OFFLINE:
        return EXIT_OFFLINE
    return EXIT_UNKNOWN


def main(
    argv: Sequence[str] | None = None,
    *,
    checker_factory: Callable[..., ConnectivityChecker] = ConnectivityChecker,
) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m netpulse.checks",
        description="Check whether one IPv4 address or hostname answers ping.",
        epilog=(
            "OFFLINE only means no ping reply was received; the device may block ping. "
            "Exit codes: 0 replied, 1 offline, 2 invalid input, 3 unknown."
        ),
    )
    parser.add_argument("target", help="IPv4 address or hostname to check")
    parser.add_argument(
        "-n", "--attempts", type=int, default=DEFAULT_ATTEMPTS, help="ping attempts (1-10)"
    )
    parser.add_argument(
        "-t",
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT_SECONDS,
        help="seconds to wait for each reply (1-30)",
    )
    args = parser.parse_args(argv)

    try:
        checker = checker_factory(attempts=args.attempts, timeout_seconds=args.timeout)
        result = checker.check(args.target)
    except ValidationError as exc:
        print(f"Invalid input: {exc}", file=sys.stderr)
        return EXIT_INVALID_INPUT

    print(format_result(result))
    return _exit_code(result.status)


if __name__ == "__main__":
    raise SystemExit(main())
