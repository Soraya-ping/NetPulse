"""The result of one connectivity check against one target.

A target is a hostname or an IPv4 address; it is not necessarily a stored
:class:`~netpulse.core.models.Device`. Turning a result into a stored
``MonitoringResult`` is left to a later milestone.

How to read the statuses (this matters, so please read it):

* ``ONLINE``   - every ping attempt received a reply.
* ``DEGRADED`` - some attempts received a reply and some did not.
* ``OFFLINE``  - ping ran normally but **no** reply came back. This does not
  prove the device is switched off: it may simply block ping (ICMP) traffic.
* ``UNKNOWN``  - the check could not be completed (DNS failure, no ``ping``
  program, unusable ping output...). Nothing is known about the device.

Latency is reported honestly. ``latency_ms`` is set only when it is known
exactly. Windows ping reports very fast replies as ``time<1ms``; such a reply
is *not* a number, so when any reply is reported that way the average cannot
be known exactly. Then ``latency_ms`` stays ``None`` and ``latency_below_ms``
holds a value the true average is strictly below (``1.0`` when every reply was
``<1ms``).
"""

from __future__ import annotations

import ipaddress
import math
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from netpulse.core.errors import ValidationError
from netpulse.core.models import DeviceStatus, MonitoringResult


class FailureKind(StrEnum):
    """Why a check did not end in a normal ONLINE/DEGRADED outcome."""

    DNS_FAILURE = "dns_failure"
    NO_REPLY = "no_reply"
    PING_NOT_FOUND = "ping_not_found"
    PING_TIMEOUT = "ping_timeout"
    PING_ERROR = "ping_error"


def _optional_number(
    value: object, field: str, *, positive: bool = False, maximum: float | None = None
) -> float | None:
    """Validate an optional finite number (>= 0, or > 0 when ``positive``)."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValidationError(f"{field} must be a number or None")
    try:
        number = float(value)
    except OverflowError:
        raise ValidationError(f"{field} is too large") from None
    if not math.isfinite(number):
        raise ValidationError(f"{field} must be a finite number, got {value}")
    if number < 0 or (positive and number == 0):
        bound = "greater than 0" if positive else "0 or more"
        raise ValidationError(f"{field} must be {bound}, got {value}")
    if maximum is not None and number > maximum:
        raise ValidationError(f"{field} must be at most {maximum}, got {value}")
    return number


def _check_consistency(
    status: DeviceStatus,
    failure: FailureKind | None,
    resolved_ip: str | None,
    latency_ms: float | None,
    latency_below_ms: float | None,
    packet_loss: float | None,
    message: str | None,
) -> None:
    """Reject combinations of fields that no real check could produce."""
    if latency_ms is not None and latency_below_ms is not None:
        raise ValidationError("latency_ms and latency_below_ms cannot both be set")

    if status in (DeviceStatus.ONLINE, DeviceStatus.DEGRADED):
        if failure is not None or message is not None:
            raise ValidationError(f"a {status.value} result must not have a failure or message")
        if resolved_ip is None:
            raise ValidationError(f"a {status.value} result needs the IP address that replied")
        if packet_loss is None:
            raise ValidationError(f"a {status.value} result needs a measured packet loss")
        if status is DeviceStatus.ONLINE and packet_loss != 0.0:
            raise ValidationError("an online result must have 0% packet loss")
        if status is DeviceStatus.DEGRADED and not 0.0 < packet_loss < 100.0:
            raise ValidationError("a degraded result must have packet loss between 0% and 100%")
        return

    # OFFLINE and UNKNOWN: nothing replied, so there is no latency to report.
    if latency_ms is not None or latency_below_ms is not None:
        raise ValidationError(f"a {status.value} result cannot have a latency")
    if message is None:
        raise ValidationError(f"a {status.value} result needs an error message")

    if status is DeviceStatus.OFFLINE:
        if failure is not FailureKind.NO_REPLY:
            raise ValidationError("an offline result must have failure kind 'no_reply'")
        if packet_loss != 100.0:
            raise ValidationError("an offline result must have 100% packet loss")
        if resolved_ip is None:
            raise ValidationError("an offline result needs the IP address that was pinged")
        return

    # UNKNOWN: the check could not be completed.
    if failure is None or failure is FailureKind.NO_REPLY:
        raise ValidationError("an unknown result needs a failure kind other than 'no_reply'")
    if packet_loss is not None:
        raise ValidationError("an unknown result cannot have a packet loss measurement")
    if failure is FailureKind.DNS_FAILURE and resolved_ip is not None:
        raise ValidationError("a DNS failure cannot have a resolved IP address")
    if failure is not FailureKind.DNS_FAILURE and resolved_ip is None:
        raise ValidationError(f"failure kind {failure.value!r} needs the resolved IP address")


@dataclass(frozen=True, slots=True)
class ConnectivityResult:
    """The outcome of checking one target. Immutable and validated on creation.

    ``target`` is exactly what was checked (hostname or IPv4 address as given);
    ``resolved_ip`` is the IPv4 address that was pinged, when there is one.
    ``packet_loss_percent`` is ``None`` unless ping actually ran.
    """

    target: str
    status: DeviceStatus
    checked_at: datetime
    resolved_ip: str | None = None
    latency_ms: float | None = None
    latency_below_ms: float | None = None
    packet_loss_percent: float | None = None
    failure_kind: FailureKind | None = None
    error_message: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.target, str) or not self.target.strip():
            raise ValidationError("target must be a non-empty string")

        try:
            status = DeviceStatus(self.status)
        except ValueError:
            raise ValidationError(f"invalid status: {self.status!r}") from None

        failure: FailureKind | None = None
        if self.failure_kind is not None:
            try:
                failure = FailureKind(self.failure_kind)
            except ValueError:
                raise ValidationError(f"invalid failure kind: {self.failure_kind!r}") from None

        resolved_ip: str | None = None
        if self.resolved_ip is not None:
            try:
                if not isinstance(self.resolved_ip, str):
                    raise TypeError("resolved_ip must be text")  # IPv4Address(5) would pass
                resolved_ip = str(ipaddress.IPv4Address(self.resolved_ip))
            except (ValueError, TypeError):
                raise ValidationError(
                    f"resolved_ip must be an IPv4 address, got {self.resolved_ip!r}"
                ) from None

        message: str | None = None
        if self.error_message is not None:
            if not isinstance(self.error_message, str) or not self.error_message.strip():
                raise ValidationError("error_message must be a non-empty string or None")
            message = self.error_message.strip()

        latency = _optional_number(self.latency_ms, "latency_ms")
        below = _optional_number(self.latency_below_ms, "latency_below_ms", positive=True)
        loss = _optional_number(self.packet_loss_percent, "packet_loss_percent", maximum=100.0)

        if not isinstance(self.checked_at, datetime):
            raise ValidationError(
                f"checked_at must be a datetime, got {type(self.checked_at).__name__}"
            )
        if self.checked_at.tzinfo is None or self.checked_at.utcoffset() is None:
            raise ValidationError("checked_at must be timezone-aware")

        _check_consistency(status, failure, resolved_ip, latency, below, loss, message)

        object.__setattr__(self, "target", self.target.strip())
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "failure_kind", failure)
        object.__setattr__(self, "resolved_ip", resolved_ip)
        object.__setattr__(self, "error_message", message)
        object.__setattr__(self, "latency_ms", latency)
        object.__setattr__(self, "latency_below_ms", below)
        object.__setattr__(self, "packet_loss_percent", loss)
        object.__setattr__(self, "checked_at", self.checked_at.astimezone(UTC))

    def to_monitoring_result(self, device_id: int) -> MonitoringResult:
        """Convert this connectivity check into a storable :class:`MonitoringResult`.

        Latency honesty is preserved: when only ``latency_below_ms`` is known
        (for example Windows ``time<1ms`` replies), ``latency_ms`` stays ``None``.
        """
        return MonitoringResult(
            device_id=device_id,
            checked_at=self.checked_at,
            status=self.status,
            latency_ms=self.latency_ms,
            packet_loss_percent=self.packet_loss_percent,
            error_message=self.error_message,
        )
