"""The connectivity checker: validate, resolve, ping, and build a result."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime

from netpulse.checks.dns_resolution import resolve_hostname
from netpulse.checks.ping import (
    DEFAULT_ATTEMPTS,
    DEFAULT_TIMEOUT_SECONDS,
    PingReport,
    run_ping,
    validate_ping_settings,
)
from netpulse.checks.target import TargetKind, validate_target
from netpulse.core.connectivity import ConnectivityResult, FailureKind
from netpulse.core.errors import (
    DnsResolutionError,
    PingExecutionError,
    PingNotFoundError,
    PingTimeoutError,
)
from netpulse.core.models import DeviceStatus

logger = logging.getLogger(__name__)

Resolver = Callable[[str], str]
Pinger = Callable[..., PingReport]
Clock = Callable[[], datetime]


def _utc_now() -> datetime:
    return datetime.now(UTC)


class ConnectivityChecker:
    """Checks whether one target answers ping.

    ``resolver``, ``pinger`` and ``clock`` can be replaced so tests run without
    real DNS, real ping or the real clock.
    """

    def __init__(
        self,
        *,
        attempts: int = DEFAULT_ATTEMPTS,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        resolver: Resolver = resolve_hostname,
        pinger: Pinger = run_ping,
        clock: Clock = _utc_now,
    ) -> None:
        validate_ping_settings(attempts, timeout_seconds)
        self._attempts = attempts
        self._timeout_seconds = timeout_seconds
        self._resolver = resolver
        self._pinger = pinger
        self._clock = clock

    @property
    def attempts(self) -> int:
        return self._attempts

    @property
    def timeout_seconds(self) -> int:
        return self._timeout_seconds

    def check(self, target: str) -> ConnectivityResult:
        """Check one target and return the result.

        Raises :class:`~netpulse.core.errors.ValidationError` if ``target`` is
        not a valid IPv4 address or hostname (no check was attempted). Every
        problem that happens *during* the check is returned as a result with
        status UNKNOWN, never raised and never hidden.
        """
        validated = validate_target(target)

        if validated.kind is TargetKind.IPV4:
            assert validated.ipv4 is not None  # guaranteed by validate_target
            ip_address = validated.ipv4
        else:
            try:
                ip_address = self._resolver(validated.original)
            except DnsResolutionError as exc:
                message = f"Could not resolve hostname {validated.original!r}: {exc}"
                return self._unknown(validated.original, None, FailureKind.DNS_FAILURE, message)

        try:
            report = self._pinger(
                ip_address, attempts=self._attempts, timeout_seconds=self._timeout_seconds
            )
        except PingNotFoundError as exc:
            return self._unknown(
                validated.original, ip_address, FailureKind.PING_NOT_FOUND, str(exc)
            )
        except PingTimeoutError as exc:
            return self._unknown(validated.original, ip_address, FailureKind.PING_TIMEOUT, str(exc))
        except PingExecutionError as exc:
            return self._unknown(validated.original, ip_address, FailureKind.PING_ERROR, str(exc))

        return self._from_report(validated.original, ip_address, report)

    def _from_report(self, target: str, ip_address: str, report: PingReport) -> ConnectivityResult:
        if report.replies_received == 0:
            return ConnectivityResult(
                target=target,
                status=DeviceStatus.OFFLINE,
                checked_at=self._clock(),
                resolved_ip=ip_address,
                packet_loss_percent=100.0,
                failure_kind=FailureKind.NO_REPLY,
                error_message=(
                    f"No ping reply received from {ip_address} after {report.attempts} "
                    "attempt(s). The device may be powered off, or it may be blocking ping "
                    "(ICMP) traffic, so this does not prove it is off."
                ),
            )
        status = (
            DeviceStatus.ONLINE
            if report.replies_received == report.attempts
            else DeviceStatus.DEGRADED
        )
        return ConnectivityResult(
            target=target,
            status=status,
            checked_at=self._clock(),
            resolved_ip=ip_address,
            latency_ms=report.latency_ms,
            latency_below_ms=report.latency_below_ms,
            packet_loss_percent=report.packet_loss_percent,
        )

    def _unknown(
        self, target: str, ip_address: str | None, kind: FailureKind, message: str
    ) -> ConnectivityResult:
        logger.info("Connectivity check for %s could not be completed: %s", target, message)
        return ConnectivityResult(
            target=target,
            status=DeviceStatus.UNKNOWN,
            checked_at=self._clock(),
            resolved_ip=ip_address,
            failure_kind=kind,
            error_message=message,
        )
