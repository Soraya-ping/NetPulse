"""Immutable runtime state snapshots for monitored devices."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from netpulse.core.connectivity import ConnectivityResult
from netpulse.core.models import DeviceStatus, MonitoringResult


class WorkerState(StrEnum):
    """Lifecycle state of a background device monitoring worker."""

    IDLE = "idle"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    STOPPED = "stopped"
    ERROR = "error"


def is_failure_status(status: DeviceStatus) -> bool:
    """Return True when ``status`` represents an unsuccessful check outcome.

    ``OFFLINE`` and ``UNKNOWN`` count as failures; ``ONLINE`` and ``DEGRADED``
    received at least one reply and reset the consecutive failure counter.
    """
    return status in (DeviceStatus.OFFLINE, DeviceStatus.UNKNOWN)


@dataclass(frozen=True, slots=True)
class DeviceMonitorState:
    """Thread-safe immutable snapshot of one device's monitoring state."""

    device_id: int
    device_name: str
    address: str
    interval_seconds: int
    worker_state: WorkerState = WorkerState.IDLE
    generation: int = 0
    last_status: DeviceStatus = DeviceStatus.UNKNOWN
    last_result: MonitoringResult | None = None
    last_connectivity_result: ConnectivityResult | None = None
    last_checked_at: datetime | None = None
    consecutive_failures: int = 0
    total_checks: int = 0
    last_error: str | None = None
