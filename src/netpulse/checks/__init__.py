"""Connectivity checks: target validation, DNS resolution and ping. Added in M2."""

from netpulse.checks.connectivity import ConnectivityChecker
from netpulse.checks.dns_resolution import resolve_hostname
from netpulse.checks.ping import (
    DEFAULT_ATTEMPTS,
    DEFAULT_TIMEOUT_SECONDS,
    PingReport,
    build_ping_command,
    parse_ping_output,
    run_ping,
)
from netpulse.checks.target import (
    TargetKind,
    ValidatedTarget,
    validate_hostname,
    validate_ipv4,
    validate_target,
)

__all__ = [
    "DEFAULT_ATTEMPTS",
    "DEFAULT_TIMEOUT_SECONDS",
    "ConnectivityChecker",
    "PingReport",
    "TargetKind",
    "ValidatedTarget",
    "build_ping_command",
    "parse_ping_output",
    "resolve_hostname",
    "run_ping",
    "validate_hostname",
    "validate_ipv4",
    "validate_target",
]
