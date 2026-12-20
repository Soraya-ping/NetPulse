"""Background per-device monitoring worker thread."""

from __future__ import annotations

import logging
import math
import threading
import time
from collections.abc import Callable
from typing import Protocol

from netpulse.core.connectivity import ConnectivityResult
from netpulse.core.errors import ValidationError
from netpulse.core.models import Device

logger = logging.getLogger(__name__)


class TargetChecker(Protocol):
    """Protocol satisfied by :class:`~netpulse.checks.ConnectivityChecker`."""

    def check(self, target: str) -> ConnectivityResult: ...


ResultCallback = Callable[[int, int, ConnectivityResult], None]
ErrorCallback = Callable[[int, int, Exception], None]
LifecycleCallback = Callable[[int, int], None]
ValidityCheck = Callable[[int, int], bool]


class DeviceWorker:
    """Runs periodic connectivity checks for one device on its own thread.

    Waiting between checks uses :meth:`threading.Event.wait`, so stopping a
    worker wakes it immediately instead of blocking for the full interval.
    """

    def __init__(
        self,
        *,
        device: Device,
        generation: int,
        checker: TargetChecker,
        on_check_result: ResultCallback,
        on_worker_error: ErrorCallback,
        on_worker_started: LifecycleCallback,
        on_worker_stopped: LifecycleCallback,
        is_valid: ValidityCheck,
        initial_delay_seconds: float = 0.0,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        if device.id is None:
            raise ValidationError("Cannot monitor a device without an id")
        if device.is_archived:
            raise ValidationError(f"Cannot monitor archived device {device.id}")
        if isinstance(generation, bool) or not isinstance(generation, int) or generation < 1:
            raise ValidationError(f"generation must be an integer >= 1, got {generation!r}")
        if (
            isinstance(initial_delay_seconds, bool)
            or not isinstance(initial_delay_seconds, int | float)
            or not math.isfinite(initial_delay_seconds)
            or initial_delay_seconds < 0
        ):
            raise ValidationError(
                f"initial_delay_seconds must be a finite number >= 0, got {initial_delay_seconds!r}"
            )

        self._device = device
        self._device_id = device.id
        self._generation = generation
        self._checker = checker
        self._on_check_result = on_check_result
        self._on_worker_error = on_worker_error
        self._on_worker_started = on_worker_started
        self._on_worker_stopped = on_worker_stopped
        self._is_valid = is_valid
        self._initial_delay_seconds = float(initial_delay_seconds)
        self._monotonic = monotonic

        self._stop_event = threading.Event()
        self._thread = threading.Thread(
            target=self._run,
            name=f"netpulse-worker-{self._device_id}-g{self._generation}",
            daemon=True,
        )

    @property
    def device(self) -> Device:
        return self._device

    @property
    def device_id(self) -> int:
        return self._device_id

    @property
    def generation(self) -> int:
        return self._generation

    @property
    def stop_requested(self) -> bool:
        return self._stop_event.is_set()

    def start(self) -> None:
        """Start the background worker thread."""
        self._thread.start()

    def request_stop(self) -> None:
        """Signal the worker to stop and wake it from any interval wait."""
        self._stop_event.set()

    def is_alive(self) -> bool:
        """Return True if the underlying thread is currently alive."""
        return self._thread.is_alive()

    def join(self, timeout: float | None = None) -> bool:
        """Wait for the worker thread to exit. Returns True if it has stopped."""
        if self._thread is threading.current_thread():
            return False
        if not self._thread.ident:
            return True
        self._thread.join(timeout=timeout)
        return not self._thread.is_alive()

    def _run(self) -> None:
        try:
            self._safe_notify_lifecycle(self._on_worker_started)

            if self._initial_delay_seconds > 0 and self._stop_event.wait(
                self._initial_delay_seconds
            ):
                return

            while not self._stop_event.is_set():
                if not self._is_valid(self._device_id, self._generation):
                    break

                cycle_start = self._monotonic()
                self._execute_one_check()

                if self._stop_event.is_set() or not self._is_valid(
                    self._device_id, self._generation
                ):
                    break

                elapsed = max(0.0, self._monotonic() - cycle_start)
                wait_seconds = max(0.0, self._device.interval_seconds - elapsed)
                if self._stop_event.wait(wait_seconds):
                    break
        finally:
            self._safe_notify_lifecycle(self._on_worker_stopped)

    def _execute_one_check(self) -> None:
        try:
            connectivity_result = self._checker.check(self._device.address)
        except Exception as exc:
            logger.exception(
                "Unexpected error checking device %d (%s, gen %d)",
                self._device_id,
                self._device.address,
                self._generation,
            )
            self._safe_notify_error(exc)
            return

        if self._stop_event.is_set() or not self._is_valid(self._device_id, self._generation):
            logger.debug(
                "Discarding stale check result for device %d (gen %d)",
                self._device_id,
                self._generation,
            )
            return

        try:
            self._on_check_result(self._device_id, self._generation, connectivity_result)
        except Exception as exc:
            logger.exception(
                "Unexpected error handling check result for device %d (gen %d)",
                self._device_id,
                self._generation,
            )
            self._safe_notify_error(exc)

    def _safe_notify_lifecycle(self, callback: LifecycleCallback) -> None:
        try:
            callback(self._device_id, self._generation)
        except Exception:
            logger.exception(
                "Lifecycle callback failed for device %d (gen %d)",
                self._device_id,
                self._generation,
            )

    def _safe_notify_error(self, exc: Exception) -> None:
        try:
            self._on_worker_error(self._device_id, self._generation, exc)
        except Exception:
            logger.exception(
                "Error callback failed for device %d (gen %d)",
                self._device_id,
                self._generation,
            )
