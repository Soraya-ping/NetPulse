"""Domain layer: models and errors. Must not import GUI or storage code."""

from netpulse.core.connectivity import ConnectivityResult, FailureKind
from netpulse.core.errors import (
    CheckError,
    ConstraintViolationError,
    DeviceNotFoundError,
    DnsResolutionError,
    DuplicateDeviceError,
    MigrationError,
    NetPulseError,
    PingExecutionError,
    PingNotFoundError,
    PingTimeoutError,
    StorageError,
    ValidationError,
)
from netpulse.core.models import Device, DeviceStatus, MonitoringResult
from netpulse.core.validation import validate_id

__all__ = [
    "CheckError",
    "ConnectivityResult",
    "ConstraintViolationError",
    "Device",
    "DeviceNotFoundError",
    "DeviceStatus",
    "DnsResolutionError",
    "DuplicateDeviceError",
    "FailureKind",
    "MigrationError",
    "MonitoringResult",
    "NetPulseError",
    "PingExecutionError",
    "PingNotFoundError",
    "PingTimeoutError",
    "StorageError",
    "ValidationError",
    "validate_id",
]
