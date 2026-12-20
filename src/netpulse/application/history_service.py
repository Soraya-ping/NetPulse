"""Application service for querying monitoring history."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from netpulse.core.errors import ValidationError
from netpulse.core.models import Device, MonitoringResult
from netpulse.core.validation import validate_id
from netpulse.storage.device_repository import DeviceRepository
from netpulse.storage.history_repository import MonitoringHistoryRepository


def _validate_time_range(since: datetime | None, until: datetime | None) -> None:
    if since is not None and until is not None:
        if since.tzinfo is None or since.utcoffset() is None:
            raise ValidationError("since must be timezone-aware")
        if until.tzinfo is None or until.utcoffset() is None:
            raise ValidationError("until must be timezone-aware")
        if since >= until:
            raise ValidationError("since must be strictly earlier than until")


def _validate_limit(limit: int | None) -> None:
    if limit is not None:
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ValidationError("limit must be an integer or None")
        if limit < 1:
            raise ValidationError("limit must be at least 1")


@dataclass(frozen=True, slots=True)
class DeviceHistoryView:
    """Structured history bundle ready for future GUI tables and charts."""

    device: Device
    results: tuple[MonitoringResult, ...]
    latest: MonitoringResult | None

    @property
    def count(self) -> int:
        return len(self.results)


class HistoryService:
    """Retrieves monitoring history for active and archived devices.

    Reuses :class:`MonitoringHistoryRepository` directly without duplicating
    SQL queries or bypassing timezone-aware timestamp validation.
    """

    def __init__(
        self,
        history_repo: MonitoringHistoryRepository,
        device_repo: DeviceRepository,
    ) -> None:
        self._history_repo = history_repo
        self._device_repo = device_repo

    def get_device_history(
        self,
        device_id: int,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int | None = None,
        newest_first: bool = True,
    ) -> list[MonitoringResult]:
        """Return monitoring history for one device (active or archived)."""
        validate_id(device_id, "device_id")
        _validate_time_range(since, until)
        _validate_limit(limit)
        return self._history_repo.get_history(
            device_id,
            since=since,
            until=until,
            limit=limit,
            newest_first=newest_first,
        )

    def get_latest_result(self, device_id: int) -> MonitoringResult | None:
        """Return the most recent monitoring result for one device, or None."""
        validate_id(device_id, "device_id")
        return self._history_repo.latest(device_id)

    def get_all_history(
        self,
        *,
        include_archived: bool = True,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int | None = None,
        newest_first: bool = True,
    ) -> list[MonitoringResult]:
        """Return combined monitoring history across stored devices.

        Each device's history is queried once via ``MonitoringHistoryRepository``
        (passing ``since``, ``until``, and ``limit`` down to SQLite), then merged
        in chronological order.
        """
        _validate_time_range(since, until)
        _validate_limit(limit)

        devices = self._device_repo.list_all(include_archived=include_archived)
        combined: list[MonitoringResult] = []
        for device in devices:
            if device.id is None:
                continue
            combined.extend(
                self._history_repo.get_history(
                    device.id,
                    since=since,
                    until=until,
                    limit=limit,
                    newest_first=newest_first,
                )
            )

        combined.sort(
            key=lambda r: (r.checked_at, r.id or 0),
            reverse=newest_first,
        )
        if limit is not None:
            return combined[:limit]
        return combined

    def get_device_history_view(
        self,
        device_id: int,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int | None = None,
        newest_first: bool = True,
    ) -> DeviceHistoryView:
        """Return a device (active or archived) together with its filtered history."""
        validate_id(device_id, "device_id")
        _validate_time_range(since, until)
        _validate_limit(limit)

        device = self._device_repo.get(device_id, include_archived=True)
        results = self._history_repo.get_history(
            device_id,
            since=since,
            until=until,
            limit=limit,
            newest_first=newest_first,
        )
        if since is None and until is None and results:
            latest = results[0] if newest_first else results[-1]
        else:
            latest = self._history_repo.latest(device_id)

        return DeviceHistoryView(
            device=device,
            results=tuple(results),
            latest=latest,
        )
