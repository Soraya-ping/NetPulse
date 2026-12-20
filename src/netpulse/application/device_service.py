"""Application service for managing devices and coordinating archival."""

from __future__ import annotations

import logging
from typing import Any

from netpulse.checks.target import validate_target
from netpulse.core.errors import ValidationError
from netpulse.core.models import DEFAULT_INTERVAL_SECONDS, Device
from netpulse.core.validation import validate_id
from netpulse.monitor.manager import DEFAULT_STOP_TIMEOUT_SECONDS, MonitorManager
from netpulse.storage.device_repository import DeviceRepository

logger = logging.getLogger(__name__)

_UNSET: Any = object()


class DeviceService:
    """Application-level CRUD and archival service for network devices.

    Validates user inputs (including IPv4/hostname syntax via M2's
    :func:`~netpulse.checks.target.validate_target`) before repository calls,
    and coordinates updates and archival with :class:`MonitorManager` so M3
    lifecycle and history-preservation safeguards are never bypassed.
    """

    def __init__(
        self,
        device_repo: DeviceRepository,
        monitor_manager: MonitorManager | None = None,
    ) -> None:
        self._device_repo = device_repo
        self._monitor_manager = monitor_manager

    def add_device(
        self,
        *,
        name: str,
        address: str,
        interval_seconds: int = DEFAULT_INTERVAL_SECONDS,
        enabled: bool = True,
    ) -> Device:
        """Validate input and store a new active device."""
        if not isinstance(address, str):
            raise ValidationError("address must be a string")
        validated_target = validate_target(address)
        device = Device(
            name=name,
            address=validated_target.original,
            interval_seconds=interval_seconds,
            enabled=enabled,
        )
        return self._device_repo.add(device)

    def get_device(self, device_id: int, *, include_archived: bool = False) -> Device:
        """Return a device by ID, raising :class:`DeviceNotFoundError` if missing."""
        validate_id(device_id, "device_id")
        return self._device_repo.get(device_id, include_archived=include_archived)

    def list_devices(
        self,
        *,
        enabled_only: bool = False,
        include_archived: bool = False,
    ) -> list[Device]:
        """List devices ordered by name."""
        return self._device_repo.list_all(
            enabled_only=enabled_only,
            include_archived=include_archived,
        )

    def list_archived_devices(self) -> list[Device]:
        """Return only archived devices ordered by name."""
        return [
            device
            for device in self._device_repo.list_all(include_archived=True)
            if device.is_archived
        ]

    def update_device(
        self,
        device_id: int,
        *,
        name: str = _UNSET,
        address: str = _UNSET,
        interval_seconds: int = _UNSET,
        enabled: bool = _UNSET,
        join_timeout: float = DEFAULT_STOP_TIMEOUT_SECONDS,
    ) -> Device:
        """Update an active device and keep any active monitoring worker in sync."""
        validate_id(device_id, "device_id")
        existing = self._device_repo.get(device_id, include_archived=False)

        new_name = existing.name if name is _UNSET else name
        if address is _UNSET:
            new_address = existing.address
        else:
            if not isinstance(address, str):
                raise ValidationError("address must be a string")
            new_address = validate_target(address).original
        new_interval = existing.interval_seconds if interval_seconds is _UNSET else interval_seconds
        new_enabled = existing.enabled if enabled is _UNSET else enabled

        candidate = Device(
            id=existing.id,
            name=new_name,
            address=new_address,
            interval_seconds=new_interval,
            enabled=new_enabled,
            created_at=existing.created_at,
            archived_at=existing.archived_at,
        )
        updated = self._device_repo.update(candidate)

        if self._monitor_manager is not None and self._monitor_manager.is_monitoring(device_id):
            if not updated.enabled:
                self._monitor_manager.stop_device(device_id, join_timeout=join_timeout)
            elif (
                updated.address != existing.address
                or updated.interval_seconds != existing.interval_seconds
                or updated.name != existing.name
            ):
                self._monitor_manager.restart_device(updated, join_timeout=join_timeout)

        return updated

    def set_device_enabled(
        self,
        device_id: int,
        enabled: bool,
        *,
        join_timeout: float = DEFAULT_STOP_TIMEOUT_SECONDS,
    ) -> Device:
        """Enable or disable monitoring eligibility for an active device."""
        if not isinstance(enabled, bool):
            raise ValidationError("enabled must be a boolean")
        return self.update_device(device_id, enabled=enabled, join_timeout=join_timeout)

    def enable_device(self, device_id: int) -> Device:
        """Mark an active device as enabled for monitoring."""
        return self.set_device_enabled(device_id, True)

    def disable_device(
        self,
        device_id: int,
        *,
        join_timeout: float = DEFAULT_STOP_TIMEOUT_SECONDS,
    ) -> Device:
        """Mark an active device as disabled and stop its worker if running."""
        return self.set_device_enabled(device_id, False, join_timeout=join_timeout)

    def archive_device(
        self,
        device_id: int,
        *,
        join_timeout: float = DEFAULT_STOP_TIMEOUT_SECONDS,
    ) -> bool:
        """Archive a device while preserving all historical monitoring records.

        When a :class:`MonitorManager` is attached, archival goes through
        ``MonitorManager.archive_device()`` so any running worker is invalidated,
        signaled, and joined without deadlocks and cannot save stale results.
        Returns ``True`` if any worker stopped cleanly (or none was running).
        """
        validate_id(device_id, "device_id")
        if self._monitor_manager is not None:
            return self._monitor_manager.archive_device(device_id, join_timeout=join_timeout)
        self._device_repo.delete(device_id)
        return True
