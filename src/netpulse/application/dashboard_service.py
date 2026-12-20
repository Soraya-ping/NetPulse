"""Application service computing live and stored dashboard statistics."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from netpulse.core.errors import ValidationError
from netpulse.core.models import Device, DeviceStatus, MonitoringResult
from netpulse.monitor.manager import MonitorManager
from netpulse.monitor.state import WorkerState
from netpulse.storage.device_repository import DeviceRepository
from netpulse.storage.history_repository import MonitoringHistoryRepository

DEFAULT_RECENT_ACTIVITY_LIMIT = 10


def _utc_now() -> datetime:
    return datetime.now(UTC)


class StatusSource(StrEnum):
    """Indicates where a device's effective status came from."""

    LIVE = "live"
    HISTORY = "history"
    NONE = "none"


@dataclass(frozen=True, slots=True)
class DeviceOverview:
    """Combined live monitoring and latest historical status for one active device.

    ``live_status`` reflects only a check completed by a live monitoring worker
    in the current session (``None`` if no live check has completed).
    ``latest_historical_status`` reflects the most recent stored database record
    (``None`` if the device has no history). ``current_status`` selects
    ``live_status`` when available, falling back to ``latest_historical_status``,
    and finally :attr:`DeviceStatus.UNKNOWN` when neither exists.
    """

    device: Device
    is_monitored: bool
    worker_state: WorkerState
    live_status: DeviceStatus | None
    latest_historical_status: DeviceStatus | None
    current_status: DeviceStatus
    status_source: StatusSource
    last_result: MonitoringResult | None
    last_checked_at: datetime | None
    has_history: bool


@dataclass(frozen=True, slots=True)
class DashboardStats:
    """Snapshot of real dashboard statistics computed from storage and live state.

    Status and availability rules:
      * Only **active** (non-archived) devices count toward active, enabled,
        disabled, status, and availability totals. ``archived_devices`` is
        reported separately.
      * A device with no live check and no stored history has
        ``current_status = DeviceStatus.UNKNOWN``, ``status_source = StatusSource.NONE``,
        and increments both ``unknown_devices`` and ``devices_without_history``.
        Devices without a known status are never counted as online or offline.
      * ``availability_percent`` is computed as:
        ``((online_devices + degraded_devices) / devices_with_known_status) * 100.0``
        where ``devices_with_known_status = online_devices + degraded_devices + offline_devices``.
        Devices with ``UNKNOWN`` status (including those without history) are
        excluded from the denominator. When ``devices_with_known_status == 0``,
        ``availability_percent`` is ``None`` to avoid division by zero.
    """

    generated_at: datetime
    total_active_devices: int
    enabled_devices: int
    disabled_devices: int
    archived_devices: int
    currently_monitored_devices: int
    online_devices: int
    degraded_devices: int
    offline_devices: int
    unknown_devices: int
    devices_without_history: int
    devices_with_known_status: int
    availability_percent: float | None
    recent_activity: tuple[MonitoringResult, ...]
    device_overviews: tuple[DeviceOverview, ...]


class DashboardService:
    """Aggregates dashboard metrics from repositories and :class:`MonitorManager`."""

    def __init__(
        self,
        device_repo: DeviceRepository,
        history_repo: MonitoringHistoryRepository,
        monitor_manager: MonitorManager,
        *,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._device_repo = device_repo
        self._history_repo = history_repo
        self._monitor_manager = monitor_manager
        self._clock = clock

    def get_dashboard_stats(
        self,
        *,
        recent_limit: int = DEFAULT_RECENT_ACTIVITY_LIMIT,
    ) -> DashboardStats:
        """Compute current dashboard statistics from real database and live state."""
        if isinstance(recent_limit, bool) or not isinstance(recent_limit, int) or recent_limit < 0:
            raise ValidationError(f"recent_limit must be an integer >= 0, got {recent_limit!r}")

        all_devices = self._device_repo.list_all(include_archived=True)
        active_devices = [d for d in all_devices if not d.is_archived]
        archived_count = len(all_devices) - len(active_devices)

        live_states = self._monitor_manager.get_all_states()
        monitored_ids = set(self._monitor_manager.active_device_ids())

        enabled_count = 0
        disabled_count = 0
        monitored_active_count = 0
        online_count = 0
        degraded_count = 0
        offline_count = 0
        unknown_count = 0
        without_history_count = 0

        overviews: list[DeviceOverview] = []
        recent_candidates: list[MonitoringResult] = []

        for device in active_devices:
            if device.id is None:
                continue
            device_id = device.id

            if device.enabled:
                enabled_count += 1
            else:
                disabled_count += 1

            is_monitored = device_id in monitored_ids
            if is_monitored:
                monitored_active_count += 1

            live = live_states.get(device_id)
            worker_state = live.worker_state if live is not None else WorkerState.IDLE
            live_status: DeviceStatus | None = (
                live.last_status if (live is not None and live.last_result is not None) else None
            )

            # Query history once per active device (serves both latest status & recent feed).
            fetch_limit = max(1, recent_limit) if recent_limit > 0 else 1
            device_recent = self._history_repo.get_history(device_id, limit=fetch_limit)
            latest_stored = device_recent[0] if device_recent else None
            latest_historical_status: DeviceStatus | None = (
                latest_stored.status if latest_stored is not None else None
            )
            if recent_limit > 0 and device_recent:
                recent_candidates.extend(device_recent)

            if live is not None and live.last_result is not None:
                current_status = live.last_status
                status_source = StatusSource.LIVE
                last_result = live.last_result
                last_checked_at = live.last_checked_at
                has_history = True
            elif latest_stored is not None:
                current_status = latest_stored.status
                status_source = StatusSource.HISTORY
                last_result = latest_stored
                last_checked_at = latest_stored.checked_at
                has_history = True
            else:
                current_status = DeviceStatus.UNKNOWN
                status_source = StatusSource.NONE
                last_result = None
                last_checked_at = None
                has_history = False
                without_history_count += 1

            if current_status is DeviceStatus.ONLINE:
                online_count += 1
            elif current_status is DeviceStatus.DEGRADED:
                degraded_count += 1
            elif current_status is DeviceStatus.OFFLINE:
                offline_count += 1
            else:
                unknown_count += 1

            overviews.append(
                DeviceOverview(
                    device=device,
                    is_monitored=is_monitored,
                    worker_state=worker_state,
                    live_status=live_status,
                    latest_historical_status=latest_historical_status,
                    current_status=current_status,
                    status_source=status_source,
                    last_result=last_result,
                    last_checked_at=last_checked_at,
                    has_history=has_history,
                )
            )

        known_status_count = online_count + degraded_count + offline_count
        availability_percent: float | None = None
        if known_status_count > 0:
            availability_percent = ((online_count + degraded_count) / known_status_count) * 100.0

        recent_candidates.sort(key=lambda r: (r.checked_at, r.id or 0), reverse=True)
        recent_activity = tuple(recent_candidates[:recent_limit]) if recent_limit > 0 else ()

        return DashboardStats(
            generated_at=self._clock().astimezone(UTC),
            total_active_devices=len(active_devices),
            enabled_devices=enabled_count,
            disabled_devices=disabled_count,
            archived_devices=archived_count,
            currently_monitored_devices=monitored_active_count,
            online_devices=online_count,
            degraded_devices=degraded_count,
            offline_devices=offline_count,
            unknown_devices=unknown_count,
            devices_without_history=without_history_count,
            devices_with_known_status=known_status_count,
            availability_percent=availability_percent,
            recent_activity=recent_activity,
            device_overviews=tuple(overviews),
        )
