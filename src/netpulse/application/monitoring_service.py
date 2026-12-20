"""Application service coordinating continuous background monitoring."""

from __future__ import annotations

from netpulse.application.errors import MonitoringLifecycleError
from netpulse.core.errors import ValidationError
from netpulse.core.validation import validate_id
from netpulse.monitor.events import MonitorEvent
from netpulse.monitor.manager import DEFAULT_STOP_TIMEOUT_SECONDS, MonitorManager
from netpulse.monitor.state import DeviceMonitorState
from netpulse.storage.device_repository import DeviceRepository


class MonitoringService:
    """Thin application-layer facade over :class:`MonitorManager`.

    Delegates all thread lifecycle, generation-token, and persistence safety
    directly to :class:`MonitorManager` without duplicating worker management.
    """

    def __init__(
        self,
        monitor_manager: MonitorManager,
        device_repo: DeviceRepository,
    ) -> None:
        self._manager = monitor_manager
        self._device_repo = device_repo

    def start_device(
        self,
        device_id: int,
        *,
        initial_delay_seconds: float = 0.0,
    ) -> bool:
        """Start monitoring an active, enabled device.

        Returns ``True`` if a worker was started, or ``False`` if the device
        is already being monitored. Raises :class:`DeviceNotFoundError` if the
        device does not exist or is archived, and
        :class:`MonitoringLifecycleError` if the device is disabled.
        """
        validate_id(device_id, "device_id")
        device = self._device_repo.get(device_id, include_archived=False)
        if not device.enabled:
            raise MonitoringLifecycleError(
                f"Cannot start monitoring disabled device {device_id} ({device.name!r})"
            )
        try:
            return self._manager.start_device(device, initial_delay_seconds=initial_delay_seconds)
        except ValidationError as exc:
            raise MonitoringLifecycleError(str(exc)) from exc

    def stop_device(
        self,
        device_id: int,
        *,
        join_timeout: float = DEFAULT_STOP_TIMEOUT_SECONDS,
    ) -> bool:
        """Stop monitoring a specific device and wait for clean thread exit."""
        validate_id(device_id, "device_id")
        return self._manager.stop_device(device_id, join_timeout=join_timeout)

    def restart_device(
        self,
        device_id: int,
        *,
        join_timeout: float = DEFAULT_STOP_TIMEOUT_SECONDS,
    ) -> bool:
        """Restart monitoring for an active, enabled device."""
        validate_id(device_id, "device_id")
        device = self._device_repo.get(device_id, include_archived=False)
        if not device.enabled:
            raise MonitoringLifecycleError(
                f"Cannot restart monitoring for disabled device {device_id} ({device.name!r})"
            )
        try:
            return self._manager.restart_device(device, join_timeout=join_timeout)
        except ValidationError as exc:
            raise MonitoringLifecycleError(str(exc)) from exc

    def start_all(self, *, stagger_seconds: float = 0.0) -> list[int]:
        """Start monitoring all active, enabled devices not already monitored."""
        return self._manager.start_all(stagger_seconds=stagger_seconds)

    def stop_all(self, *, join_timeout: float = DEFAULT_STOP_TIMEOUT_SECONDS) -> bool:
        """Stop all active monitoring workers."""
        return self._manager.stop_all(join_timeout=join_timeout)

    def sync_devices(
        self,
        *,
        join_timeout: float = DEFAULT_STOP_TIMEOUT_SECONDS,
        stagger_seconds: float = 0.0,
    ) -> dict[str, list[int]]:
        """Reconcile running workers with active, enabled devices in storage."""
        return self._manager.sync_devices(
            join_timeout=join_timeout,
            stagger_seconds=stagger_seconds,
        )

    def is_monitoring(self, device_id: int) -> bool:
        """Return True if ``device_id`` currently has an active worker."""
        validate_id(device_id, "device_id")
        return self._manager.is_monitoring(device_id)

    def active_device_ids(self) -> list[int]:
        """Return sorted IDs of currently monitored devices."""
        return self._manager.active_device_ids()

    def get_state(self, device_id: int) -> DeviceMonitorState | None:
        """Return the latest monitoring state snapshot for one device, if any."""
        validate_id(device_id, "device_id")
        return self._manager.get_state(device_id)

    def get_all_states(self) -> dict[int, DeviceMonitorState]:
        """Return a snapshot mapping device IDs to their latest monitor state."""
        return self._manager.get_all_states()

    def get_event(self, *, timeout: float | None = 0.0) -> MonitorEvent | None:
        """Retrieve the next monitoring event from the bounded event queue."""
        return self._manager.event_queue.get(timeout=timeout)

    def drain_events(self, *, max_items: int | None = None) -> list[MonitorEvent]:
        """Atomically drain queued monitoring events in FIFO order."""
        return self._manager.event_queue.drain(max_items=max_items)

    @property
    def dropped_event_count(self) -> int:
        """Number of unread events evicted due to queue overflow."""
        return self._manager.event_queue.dropped_count
