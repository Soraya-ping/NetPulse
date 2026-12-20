"""Application-layer exception hierarchy."""

from __future__ import annotations

from netpulse.core.errors import NetPulseError


class ApplicationError(NetPulseError):
    """Base error for application service operations."""


class ApplicationLifecycleError(ApplicationError):
    """Raised when an operation is attempted on a closed or invalid application state."""


class MonitoringLifecycleError(ApplicationError):
    """Raised when a monitoring lifecycle transition is not permitted or fails."""


class SettingsError(ApplicationError):
    """Raised when application settings cannot be loaded, parsed, or saved."""


class ExportError(ApplicationError):
    """Raised when monitoring data cannot be exported to a file."""


class ExportFileExistsError(ExportError):
    """Raised when an export target already exists and overwrite is disabled."""
