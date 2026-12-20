"""Exception hierarchy shared across NetPulse layers."""

from __future__ import annotations


class NetPulseError(Exception):
    """Base class for all NetPulse-specific errors."""


class ValidationError(NetPulseError, ValueError):
    """Raised when a model or argument holds an invalid value."""


class StorageError(NetPulseError):
    """Raised when a database operation fails."""


class ConstraintViolationError(StorageError):
    """Raised when SQLite rejects a statement because of a constraint.

    ``kind`` is one of ``"unique"``, ``"foreign_key"``, ``"check"``,
    ``"not_null"`` or ``"other"``.
    """

    def __init__(self, message: str, *, kind: str = "other") -> None:
        super().__init__(message)
        self.kind = kind


class DuplicateDeviceError(StorageError):
    """Raised when a device name is already in use."""


class DeviceNotFoundError(StorageError):
    """Raised when a referenced device does not exist."""


class MigrationError(StorageError):
    """Raised when the database schema cannot be created or upgraded."""


class CheckError(NetPulseError):
    """Raised when a connectivity check cannot be carried out.

    This is different from :class:`ValidationError`: validation errors mean the
    *input* was wrong, while a ``CheckError`` means the input was fine but
    something went wrong while checking (DNS failure, ping program problems).
    """


class DnsResolutionError(CheckError):
    """Raised when a hostname cannot be resolved to a usable IPv4 address."""


class PingNotFoundError(CheckError):
    """Raised when the operating system's ``ping`` program cannot be found."""


class PingExecutionError(CheckError):
    """Raised when ``ping`` could not run properly or its output was not usable."""


class PingTimeoutError(PingExecutionError):
    """Raised when the ``ping`` process itself hung and had to be stopped."""
