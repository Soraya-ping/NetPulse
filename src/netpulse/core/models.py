"""Domain models: devices, statuses and monitoring results.

These are plain, immutable dataclasses. They validate themselves on creation
and know nothing about SQLite or the GUI.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from netpulse.core.errors import ValidationError
from netpulse.core.validation import validate_id

MAX_NAME_LENGTH = 100
MAX_ADDRESS_LENGTH = 253  # longest valid DNS name
MIN_INTERVAL_SECONDS = 1
MAX_INTERVAL_SECONDS = 86_400
DEFAULT_INTERVAL_SECONDS = 30


class DeviceStatus(StrEnum):
    """Outcome of a connectivity check for a device."""

    UNKNOWN = "unknown"
    ONLINE = "online"
    DEGRADED = "degraded"
    OFFLINE = "offline"


def _normalize_utc(value: object, field: str) -> datetime:
    """Return ``value`` as a UTC datetime; reject non-datetimes and naive values."""
    if not isinstance(value, datetime):
        raise ValidationError(f"{field} must be a datetime, got {type(value).__name__}")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValidationError(f"{field} must be timezone-aware")
    return value.astimezone(UTC)


def _require_int(value: object, field: str, *, minimum: int, maximum: int | None = None) -> int:
    """Validate an integer (booleans are rejected) within an inclusive range."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(f"{field} must be an integer, got {type(value).__name__}")
    if value < minimum or (maximum is not None and value > maximum):
        bound = f"between {minimum} and {maximum}" if maximum is not None else f"{minimum} or more"
        raise ValidationError(f"{field} must be {bound}, got {value}")
    return value


@dataclass(frozen=True, slots=True)
class Device:
    """A network device (host or IP address) to monitor.

    ``id`` and ``created_at`` are ``None`` until the device is stored.
    ``archived_at`` is ``None`` for an active device; once a device has been
    deleted it is archived (kept for its history) and this holds the time.
    ``address`` is a hostname or IP address; its syntax is not resolved or
    verified here, only checked for obvious problems (empty, whitespace).
    """

    name: str
    address: str
    interval_seconds: int = DEFAULT_INTERVAL_SECONDS
    enabled: bool = True
    id: int | None = None
    created_at: datetime | None = None
    archived_at: datetime | None = None

    @property
    def is_archived(self) -> bool:
        """True if the device was deleted and is kept only for its history."""
        return self.archived_at is not None

    def __post_init__(self) -> None:
        if not isinstance(self.name, str):
            raise ValidationError("name must be a string")
        if not isinstance(self.address, str):
            raise ValidationError("address must be a string")

        name = self.name.strip()
        address = self.address.strip()
        if not name:
            raise ValidationError("name must not be empty")
        if len(name) > MAX_NAME_LENGTH:
            raise ValidationError(f"name must be at most {MAX_NAME_LENGTH} characters")
        if not address:
            raise ValidationError("address must not be empty")
        if len(address) > MAX_ADDRESS_LENGTH:
            raise ValidationError(f"address must be at most {MAX_ADDRESS_LENGTH} characters")
        if any(ch.isspace() for ch in address):
            raise ValidationError("address must not contain whitespace")
        if not isinstance(self.enabled, bool):
            raise ValidationError("enabled must be a boolean")

        _require_int(
            self.interval_seconds,
            "interval_seconds",
            minimum=MIN_INTERVAL_SECONDS,
            maximum=MAX_INTERVAL_SECONDS,
        )
        if self.id is not None:
            validate_id(self.id, "id")

        object.__setattr__(self, "name", name)
        object.__setattr__(self, "address", address)
        if self.created_at is not None:
            object.__setattr__(self, "created_at", _normalize_utc(self.created_at, "created_at"))
        if self.archived_at is not None:
            object.__setattr__(self, "archived_at", _normalize_utc(self.archived_at, "archived_at"))


@dataclass(frozen=True, slots=True)
class MonitoringResult:
    """The outcome of one connectivity check against one device.

    ``latency_ms`` is ``None`` when no reply was received.
    ``packet_loss_percent`` is ``None`` when it was not measured.
    ``id`` is ``None`` until the result is stored.
    """

    device_id: int
    checked_at: datetime
    status: DeviceStatus
    latency_ms: float | None = None
    packet_loss_percent: float | None = None
    error_message: str | None = None
    id: int | None = None

    def __post_init__(self) -> None:
        validate_id(self.device_id, "device_id")
        if self.id is not None:
            validate_id(self.id, "id")

        try:
            status = DeviceStatus(self.status)
        except ValueError:
            raise ValidationError(f"invalid status: {self.status!r}") from None

        latency = self._optional_number(self.latency_ms, "latency_ms", maximum=None)
        loss = self._optional_number(self.packet_loss_percent, "packet_loss_percent", maximum=100.0)
        if self.error_message is not None and not isinstance(self.error_message, str):
            raise ValidationError("error_message must be a string or None")

        object.__setattr__(self, "checked_at", _normalize_utc(self.checked_at, "checked_at"))
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "latency_ms", latency)
        object.__setattr__(self, "packet_loss_percent", loss)

    @staticmethod
    def _optional_number(value: object, field: str, *, maximum: float | None) -> float | None:
        """Validate an optional finite number that is >= 0 (and <= ``maximum``)."""
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValidationError(f"{field} must be a number or None")
        number = float(value)
        if not math.isfinite(number) or number < 0:
            raise ValidationError(f"{field} must be a finite number >= 0, got {value}")
        if maximum is not None and number > maximum:
            raise ValidationError(f"{field} must be at most {maximum}, got {value}")
        return number
