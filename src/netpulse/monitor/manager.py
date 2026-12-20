"""MonitorManager: coordinates per-device workers, state, persistence and events."""

from __future__ import annotations

import logging
import math
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from types import TracebackType

from netpulse.checks.connectivity import ConnectivityChecker
from netpulse.core.connectivity import ConnectivityResult
from netpulse.core.errors import DeviceNotFoundError, StorageError, ValidationError
from netpulse.core.models import Device, DeviceStatus
from netpulse.core.validation import validate_id
from netpulse.monitor.events import (
    DEFAULT_EVENT_QUEUE_SIZE,
    BoundedEventQueue,
    MonitorEvent,
    MonitorEventKind,
)
from netpulse.monitor.state import DeviceMonitorState, WorkerState, is_failure_status
from netpulse.monitor.worker import DeviceWorker, TargetChecker
from netpulse.storage.device_repository import DeviceRepository
from netpulse.storage.history_repository import MonitoringHistoryRepository

logger = logging.getLogger(__name__)

DEFAULT_STOP_TIMEOUT_SECONDS = 5.0


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _validate_non_negative_float(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValidationError(f"{name} must be a number, got {value!r}")
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise ValidationError(f"{name} must be a finite number >= 0, got {value!r}")
    return number


class MonitorManager:
    """Manages one background :class:`DeviceWorker` per active monitored device.

    Concurrency and lock ordering:
      * ``_lock`` (``RLock``) protects in-memory worker registry, generations
        and state snapshots. It is never held during ``worker.join()`` or while
        acquiring ``_persistence_lock``.
      * ``_persistence_lock`` (``Lock``) serializes database result writes
        against device archival so an archived device can never receive new
        monitoring records after archival. It is never held during
        ``worker.join()``.
    """

    def __init__(
        self,
        device_repo: DeviceRepository,
        history_repo: MonitoringHistoryRepository,
        checker: TargetChecker | None = None,
        *,
        event_queue: BoundedEventQueue | None = None,
        event_queue_size: int = DEFAULT_EVENT_QUEUE_SIZE,
        clock: Callable[[], datetime] = _utc_now,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._device_repo = device_repo
        self._history_repo = history_repo
        self._checker: TargetChecker = ConnectivityChecker() if checker is None else checker
        self._event_queue = (
            BoundedEventQueue(event_queue_size) if event_queue is None else event_queue
        )
        self._clock = clock
        self._monotonic = monotonic

        self._lock = threading.RLock()
        self._persistence_lock = threading.Lock()
        self._workers: dict[int, DeviceWorker] = {}
        self._generations: dict[int, int] = {}
        self._states: dict[int, DeviceMonitorState] = {}

    @property
    def event_queue(self) -> BoundedEventQueue:
        """Bounded FIFO event queue for GUI/CLI consumers."""
        return self._event_queue

    def __enter__(self) -> MonitorManager:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.stop_all()

    def is_monitoring(self, device_id: int) -> bool:
        """Return True if ``device_id`` currently has an active registered worker."""
        validate_id(device_id, "device_id")
        with self._lock:
            return device_id in self._workers

    def active_device_ids(self) -> list[int]:
        """Return sorted IDs of all devices currently registered for monitoring."""
        with self._lock:
            return sorted(self._workers.keys())

    def get_state(self, device_id: int) -> DeviceMonitorState | None:
        """Return the latest immutable state snapshot for ``device_id``, or None."""
        validate_id(device_id, "device_id")
        with self._lock:
            return self._states.get(device_id)

    def get_all_states(self) -> dict[int, DeviceMonitorState]:
        """Return a shallow copy of all device state snapshots keyed by device ID."""
        with self._lock:
            return dict(self._states)

    def start_device(
        self,
        device_or_id: Device | int,
        *,
        initial_delay_seconds: float = 0.0,
    ) -> bool:
        """Start monitoring one active, enabled device.

        Returns ``True`` if a new worker was started, or ``False`` if the device
        is already being monitored (preventing duplicate workers).
        Raises :class:`ValidationError` for unsaved, archived, or disabled
        devices, and :class:`DeviceNotFoundError` if an integer ID is not found
        among active devices.
        """
        delay = _validate_non_negative_float(initial_delay_seconds, "initial_delay_seconds")
        device = self._resolve_device(device_or_id)

        if device.id is None:
            raise ValidationError("Cannot monitor a device without an id")
        if device.is_archived:
            raise ValidationError(f"Cannot monitor archived device {device.id}")
        if not device.enabled:
            raise ValidationError(f"Cannot monitor disabled device {device.id}")

        device_id = device.id
        with self._lock:
            if device_id in self._workers:
                logger.debug("Device %d is already being monitored; skipping duplicate", device_id)
                return False

            generation = self._generations.get(device_id, 0) + 1
            self._generations[device_id] = generation

            worker = DeviceWorker(
                device=device,
                generation=generation,
                checker=self._checker,
                on_check_result=self._handle_check_result,
                on_worker_error=self._handle_worker_error,
                on_worker_started=self._handle_worker_started,
                on_worker_stopped=self._handle_worker_stopped,
                is_valid=self._is_current_worker,
                initial_delay_seconds=delay,
                monotonic=self._monotonic,
            )
            self._workers[device_id] = worker

            previous = self._states.get(device_id)
            self._states[device_id] = DeviceMonitorState(
                device_id=device_id,
                device_name=device.name,
                address=device.address,
                interval_seconds=device.interval_seconds,
                worker_state=WorkerState.STARTING,
                generation=generation,
                last_status=previous.last_status if previous else DeviceStatus.UNKNOWN,
                last_result=previous.last_result if previous else None,
                last_connectivity_result=(previous.last_connectivity_result if previous else None),
                last_checked_at=previous.last_checked_at if previous else None,
                consecutive_failures=previous.consecutive_failures if previous else 0,
                total_checks=previous.total_checks if previous else 0,
                last_error=None,
            )

        worker.start()
        return True

    def stop_device(
        self,
        device_id: int,
        *,
        join_timeout: float = DEFAULT_STOP_TIMEOUT_SECONDS,
    ) -> bool:
        """Stop monitoring ``device_id`` and wait for its worker thread to exit.

        Returns ``True`` if no worker was running or the worker exited before
        ``join_timeout`` elapsed. Never holds any lock while joining.
        """
        validate_id(device_id, "device_id")
        timeout = _validate_non_negative_float(join_timeout, "join_timeout")

        with self._lock:
            worker = self._workers.pop(device_id, None)
            if worker is None:
                return True
            self._generations[device_id] = self._generations.get(device_id, 0) + 1
            state = self._states.get(device_id)
            if state is not None:
                self._states[device_id] = replace(state, worker_state=WorkerState.STOPPING)
            worker.request_stop()

        joined = worker.join(timeout=timeout)

        with self._lock:
            state = self._states.get(device_id)
            if state is not None and device_id not in self._workers:
                self._states[device_id] = replace(state, worker_state=WorkerState.STOPPED)
        return joined

    def restart_device(
        self,
        device_or_id: Device | int,
        *,
        join_timeout: float = DEFAULT_STOP_TIMEOUT_SECONDS,
    ) -> bool:
        """Stop any existing worker for the device and start a fresh one.

        Bumping the generation token guarantees that if the previous worker had
        a probe in flight, its stale result will be discarded.
        """
        device = self._resolve_device(device_or_id)
        if device.id is None:
            raise ValidationError("Cannot restart monitoring for a device without an id")
        self.stop_device(device.id, join_timeout=join_timeout)
        return self.start_device(device)

    def archive_device(
        self,
        device_id: int,
        *,
        join_timeout: float = DEFAULT_STOP_TIMEOUT_SECONDS,
    ) -> bool:
        """Stop monitoring ``device_id`` and archive it while preserving history.

        Deadlock-free archival order:
          1. Invalidate generation, deregister worker, and signal stop under ``_lock``.
          2. Release ``_lock``.
          3. Acquire ``_persistence_lock`` solely for ``device_repo.delete(device_id)``.
          4. Release ``_persistence_lock``.
          5. Join the worker thread with no locks held.
        """
        validate_id(device_id, "device_id")
        timeout = _validate_non_negative_float(join_timeout, "join_timeout")

        with self._lock:
            self._generations[device_id] = self._generations.get(device_id, 0) + 1
            worker = self._workers.pop(device_id, None)
            state = self._states.get(device_id)
            if state is not None and worker is not None:
                self._states[device_id] = replace(state, worker_state=WorkerState.STOPPING)
            if worker is not None:
                worker.request_stop()

        joined = True
        try:
            with self._persistence_lock:
                self._device_repo.delete(device_id)
        finally:
            if worker is not None:
                joined = worker.join(timeout=timeout)
                with self._lock:
                    state = self._states.get(device_id)
                    if state is not None and device_id not in self._workers:
                        self._states[device_id] = replace(state, worker_state=WorkerState.STOPPED)

        return joined

    def start_all(self, *, stagger_seconds: float = 0.0) -> list[int]:
        """Start workers for all active, enabled devices not already monitored.

        ``stagger_seconds`` spaces out initial check delays across newly
        started workers to avoid thundering-herd spikes.
        """
        stagger = _validate_non_negative_float(stagger_seconds, "stagger_seconds")
        devices = self._device_repo.list_all(enabled_only=True)
        started: list[int] = []
        for idx, device in enumerate(devices):
            if device.id is None:
                continue
            if self.start_device(device, initial_delay_seconds=idx * stagger):
                started.append(device.id)
        return started

    def stop_all(self, *, join_timeout: float = DEFAULT_STOP_TIMEOUT_SECONDS) -> bool:
        """Stop all active workers and wait up to ``join_timeout`` total seconds."""
        timeout = _validate_non_negative_float(join_timeout, "join_timeout")

        with self._lock:
            workers = list(self._workers.items())
            self._workers.clear()
            for device_id, worker in workers:
                self._generations[device_id] = self._generations.get(device_id, 0) + 1
                state = self._states.get(device_id)
                if state is not None:
                    self._states[device_id] = replace(state, worker_state=WorkerState.STOPPING)
                worker.request_stop()

        deadline = self._monotonic() + timeout
        all_joined = True
        for _, worker in workers:
            remaining = max(0.0, deadline - self._monotonic())
            if not worker.join(timeout=remaining):
                all_joined = False

        with self._lock:
            for device_id, _ in workers:
                state = self._states.get(device_id)
                if state is not None and device_id not in self._workers:
                    self._states[device_id] = replace(state, worker_state=WorkerState.STOPPED)

        return all_joined

    def sync_devices(
        self,
        *,
        join_timeout: float = DEFAULT_STOP_TIMEOUT_SECONDS,
        stagger_seconds: float = 0.0,
    ) -> dict[str, list[int]]:
        """Reconcile running workers against active, enabled devices in storage."""
        timeout = _validate_non_negative_float(join_timeout, "join_timeout")
        stagger = _validate_non_negative_float(stagger_seconds, "stagger_seconds")

        enabled_devices = self._device_repo.list_all(enabled_only=True)
        desired: dict[int, Device] = {
            device.id: device for device in enabled_devices if device.id is not None
        }

        with self._lock:
            running_snapshot: dict[int, Device] = {
                device_id: worker.device for device_id, worker in self._workers.items()
            }

        stopped: list[int] = []
        restarted: list[int] = []
        started: list[int] = []

        for device_id in sorted(running_snapshot):
            if device_id not in desired:
                self.stop_device(device_id, join_timeout=timeout)
                stopped.append(device_id)

        start_index = 0
        for device_id in sorted(desired):
            device = desired[device_id]
            current = running_snapshot.get(device_id)
            if current is None:
                if self.start_device(device, initial_delay_seconds=start_index * stagger):
                    started.append(device_id)
                    start_index += 1
            elif (
                current.address != device.address
                or current.interval_seconds != device.interval_seconds
                or current.name != device.name
            ):
                if self.restart_device(device, join_timeout=timeout):
                    restarted.append(device_id)

        return {"started": started, "stopped": stopped, "restarted": restarted}

    def _resolve_device(self, device_or_id: Device | int) -> Device:
        if isinstance(device_or_id, Device):
            return device_or_id
        validate_id(device_or_id, "device_id")
        return self._device_repo.get(device_or_id, include_archived=False)

    def _is_current_worker(self, device_id: int, generation: int) -> bool:
        with self._lock:
            worker = self._workers.get(device_id)
            return (
                worker is not None
                and self._generations.get(device_id) == generation
                and worker.generation == generation
                and not worker.stop_requested
            )

    def _handle_worker_started(self, device_id: int, generation: int) -> None:
        with self._lock:
            if not self._is_current_worker(device_id, generation):
                return
            state = self._states.get(device_id)
            if state is not None:
                self._states[device_id] = replace(state, worker_state=WorkerState.RUNNING)

        self._event_queue.put(
            MonitorEvent(
                kind=MonitorEventKind.WORKER_STARTED,
                device_id=device_id,
                timestamp=self._clock(),
                generation=generation,
            )
        )

    def _handle_worker_stopped(self, device_id: int, generation: int) -> None:
        with self._lock:
            worker = self._workers.get(device_id)
            if worker is not None and worker.generation == generation:
                self._workers.pop(device_id, None)
            state = self._states.get(device_id)
            if state is not None and state.generation == generation:
                self._states[device_id] = replace(state, worker_state=WorkerState.STOPPED)

        self._event_queue.put(
            MonitorEvent(
                kind=MonitorEventKind.WORKER_STOPPED,
                device_id=device_id,
                timestamp=self._clock(),
                generation=generation,
            )
        )

    def _handle_worker_error(self, device_id: int, generation: int, exc: Exception) -> None:
        message = f"{type(exc).__name__}: {exc}"
        with self._lock:
            if not self._is_current_worker(device_id, generation):
                return
            state = self._states.get(device_id)
            if state is not None:
                self._states[device_id] = replace(
                    state,
                    worker_state=WorkerState.ERROR,
                    last_error=message,
                )

        self._event_queue.put(
            MonitorEvent(
                kind=MonitorEventKind.WORKER_ERROR,
                device_id=device_id,
                timestamp=self._clock(),
                generation=generation,
                error_message=message,
            )
        )

    def _handle_check_result(
        self,
        device_id: int,
        generation: int,
        connectivity_result: ConnectivityResult,
    ) -> None:
        if not self._is_current_worker(device_id, generation):
            return

        monitoring_result = connectivity_result.to_monitoring_result(device_id)

        with self._persistence_lock:
            if not self._is_current_worker(device_id, generation):
                return

            try:
                active_device = self._device_repo.get(device_id, include_archived=False)
            except DeviceNotFoundError:
                logger.info(
                    "Device %d was archived or removed before result persistence; "
                    "discarding result and stopping worker (gen %d)",
                    device_id,
                    generation,
                )
                self._invalidate_worker_from_inside(device_id, generation)
                return
            except StorageError as exc:
                logger.exception(
                    "Database error verifying device %d before saving result (gen %d)",
                    device_id,
                    generation,
                )
                self._handle_worker_error(device_id, generation, exc)
                return

            if active_device.is_archived:
                self._invalidate_worker_from_inside(device_id, generation)
                return

            try:
                stored_result = self._history_repo.add(monitoring_result)
            except DeviceNotFoundError:
                logger.info(
                    "Device %d disappeared during result save; stopping worker (gen %d)",
                    device_id,
                    generation,
                )
                self._invalidate_worker_from_inside(device_id, generation)
                return
            except StorageError as exc:
                logger.exception(
                    "Database error persisting result for device %d (gen %d)",
                    device_id,
                    generation,
                )
                self._handle_worker_error(device_id, generation, exc)
                return

        previous_status: DeviceStatus | None = None
        status_changed = False

        with self._lock:
            if not self._is_current_worker(device_id, generation):
                return
            state = self._states.get(device_id)
            if state is None:
                return

            previous_status = state.last_status
            has_prior_check = state.total_checks > 0
            status_changed = has_prior_check and previous_status is not stored_result.status
            failures = (
                state.consecutive_failures + 1 if is_failure_status(stored_result.status) else 0
            )
            self._states[device_id] = replace(
                state,
                worker_state=WorkerState.RUNNING,
                last_status=stored_result.status,
                last_result=stored_result,
                last_connectivity_result=connectivity_result,
                last_checked_at=stored_result.checked_at,
                consecutive_failures=failures,
                total_checks=state.total_checks + 1,
                last_error=stored_result.error_message,
            )

        now = self._clock()
        self._event_queue.put(
            MonitorEvent(
                kind=MonitorEventKind.CHECK_COMPLETED,
                device_id=device_id,
                timestamp=now,
                generation=generation,
                result=stored_result,
                connectivity_result=connectivity_result,
                previous_status=previous_status,
                current_status=stored_result.status,
                error_message=stored_result.error_message,
            )
        )
        if status_changed:
            self._event_queue.put(
                MonitorEvent(
                    kind=MonitorEventKind.STATUS_CHANGED,
                    device_id=device_id,
                    timestamp=now,
                    generation=generation,
                    result=stored_result,
                    connectivity_result=connectivity_result,
                    previous_status=previous_status,
                    current_status=stored_result.status,
                )
            )

    def _invalidate_worker_from_inside(self, device_id: int, generation: int) -> None:
        with self._lock:
            worker = self._workers.get(device_id)
            if worker is not None and worker.generation == generation:
                self._generations[device_id] = self._generations.get(device_id, 0) + 1
                self._workers.pop(device_id, None)
                worker.request_stop()
