"""Thread-safe GUI helpers for async connectivity checks, analytics, and exports."""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar

from netpulse.application.errors import ExportFileExistsError
from netpulse.application.export_service import ExportResult
from netpulse.checks.connectivity import ConnectivityChecker
from netpulse.checks.target import validate_target
from netpulse.core.connectivity import ConnectivityResult
from netpulse.core.errors import NetPulseError, ValidationError
from netpulse.monitor.worker import TargetChecker

logger = logging.getLogger(__name__)

T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class CheckOutcome:
    """Result delivered from a background connectivity-check thread."""

    request_id: int
    target: str
    result: ConnectivityResult | None = None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class TaskOutcome[T]:
    """Result delivered from a cancellable background task."""

    request_id: int
    result: T | None = None
    error: str | None = None
    cancelled: bool = False
    file_exists: bool = False


class ConnectivityCheckRunner:
    """Executes one-shot M2 connectivity checks off the Tkinter main thread.

    Results are placed onto a thread-safe :class:`queue.Queue` so the GUI can
    poll them safely via ``after()`` without touching widgets from worker
    threads.
    """

    def __init__(
        self,
        checker_factory: Callable[[], TargetChecker] | None = None,
    ) -> None:
        self._checker_factory: Callable[[], TargetChecker] = (
            checker_factory if checker_factory is not None else ConnectivityChecker
        )
        self._queue: queue.Queue[CheckOutcome] = queue.Queue()
        self._lock = threading.Lock()
        self._request_counter = 0
        self._in_flight = False
        self._active_thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        """Return True while a manual connectivity check is in progress."""
        with self._lock:
            return self._in_flight

    def start_check(self, target: str) -> int:
        """Validate ``target`` and run a connectivity check on a daemon thread.

        Raises :class:`ValidationError` immediately if ``target`` is invalid
        or if a check is already running.
        """
        validated = validate_target(target)
        with self._lock:
            if self._in_flight:
                raise ValidationError("A connectivity check is already in progress.")
            self._request_counter += 1
            request_id = self._request_counter
            self._in_flight = True

        thread = threading.Thread(
            target=self._run_worker,
            args=(request_id, validated.original),
            name=f"netpulse-check-{request_id}",
            daemon=True,
        )
        with self._lock:
            self._active_thread = thread
        thread.start()
        return request_id

    def poll_results(self) -> list[CheckOutcome]:
        """Drain all completed check outcomes without blocking."""
        outcomes: list[CheckOutcome] = []
        while True:
            try:
                outcomes.append(self._queue.get_nowait())
            except queue.Empty:
                break
        return outcomes

    def _run_worker(self, request_id: int, target: str) -> None:
        try:
            checker = self._checker_factory()
            result = checker.check(target)
            self._queue.put(CheckOutcome(request_id=request_id, target=target, result=result))
        except NetPulseError as exc:
            self._queue.put(CheckOutcome(request_id=request_id, target=target, error=str(exc)))
        except Exception as exc:  # pragma: no cover - defensive guard
            logger.exception("Unexpected error during manual connectivity check for %s", target)
            self._queue.put(
                CheckOutcome(
                    request_id=request_id,
                    target=target,
                    error=f"Unexpected error while checking {target}: {exc}",
                )
            )
        finally:
            with self._lock:
                self._in_flight = False


class LatestTaskRunner[T]:
    """Runs background tasks where only the most recent submission is valid.

    Designed for GUI filter/analytics queries:
      * Each :meth:`submit` assigns a strictly increasing ``request_id`` and
        signals the previous task's cancellation event.
      * Stale or cancelled worker outcomes are never returned by
        :meth:`poll_latest`, preventing slower older queries from overwriting
        newer filter selections.
      * :meth:`shutdown` cancels in-flight work, invalidates all pending
        request IDs, drains queued results, and blocks future submissions.
    """

    def __init__(self, *, name_prefix: str = "netpulse-task") -> None:
        self._name_prefix = name_prefix
        self._queue: queue.Queue[TaskOutcome[T]] = queue.Queue()
        self._lock = threading.Lock()
        self._latest_request_id = 0
        self._active_cancel: threading.Event | None = None
        self._in_flight_count = 0
        self._closed = False
        self._threads: set[threading.Thread] = set()

    @property
    def latest_request_id(self) -> int:
        """Return the generation ID of the most recent submission."""
        with self._lock:
            return self._latest_request_id

    @property
    def is_running(self) -> bool:
        """Return True while any worker thread is still executing."""
        with self._lock:
            return self._in_flight_count > 0

    @property
    def is_closed(self) -> bool:
        """Return True after :meth:`shutdown` has been called."""
        with self._lock:
            return self._closed

    def is_current(self, request_id: int) -> bool:
        """Return True only if ``request_id`` is still the active, unclosed request."""
        with self._lock:
            return (not self._closed) and request_id == self._latest_request_id

    def submit(self, work: Callable[[threading.Event], T]) -> int | None:
        """Cancel any older task and run ``work(cancel_event)`` on a daemon thread.

        Returns the new ``request_id``, or ``None`` if the runner is already shut down.
        """
        cancel_event = threading.Event()
        with self._lock:
            if self._closed:
                return None
            if self._active_cancel is not None:
                self._active_cancel.set()
            self._latest_request_id += 1
            request_id = self._latest_request_id
            self._active_cancel = cancel_event
            self._in_flight_count += 1

        thread = threading.Thread(
            target=self._run_worker,
            args=(request_id, work, cancel_event),
            name=f"{self._name_prefix}-{request_id}",
            daemon=True,
        )
        with self._lock:
            self._threads.add(thread)
        thread.start()
        return request_id

    def poll_latest(self) -> TaskOutcome[T] | None:
        """Drain the queue and return only the outcome matching the latest request.

        All stale, cancelled, or post-shutdown outcomes are silently discarded.
        """
        with self._lock:
            if self._closed:
                self._drain_queue_locked()
                return None
            current_id = self._latest_request_id

        matched: TaskOutcome[T] | None = None
        while True:
            try:
                outcome = self._queue.get_nowait()
            except queue.Empty:
                break
            if outcome.cancelled:
                continue
            if outcome.request_id == current_id:
                matched = outcome
        return matched

    def cancel_pending(self) -> None:
        """Invalidate the current request and signal its cancellation event."""
        with self._lock:
            if self._active_cancel is not None:
                self._active_cancel.set()
                self._active_cancel = None
            self._latest_request_id += 1
            self._drain_queue_locked()

    def shutdown(self) -> None:
        """Permanently stop accepting tasks and cancel all in-flight work."""
        with self._lock:
            self._closed = True
            if self._active_cancel is not None:
                self._active_cancel.set()
                self._active_cancel = None
            self._latest_request_id += 1
            self._drain_queue_locked()

    def wait_idle(self, timeout: float = 2.0) -> bool:
        """Wait for spawned worker threads to finish (primarily for tests)."""
        with self._lock:
            threads = list(self._threads)
        for thread in threads:
            thread.join(timeout=timeout)
        return not self.is_running

    def _drain_queue_locked(self) -> None:
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    def _run_worker(
        self,
        request_id: int,
        work: Callable[[threading.Event], T],
        cancel_event: threading.Event,
    ) -> None:
        current = threading.current_thread()
        try:
            if cancel_event.is_set() or not self.is_current(request_id):
                return
            result = work(cancel_event)
            if cancel_event.is_set() or not self.is_current(request_id):
                return
            self._queue.put(TaskOutcome(request_id=request_id, result=result))
        except NetPulseError as exc:
            if not cancel_event.is_set() and self.is_current(request_id):
                self._queue.put(TaskOutcome(request_id=request_id, error=str(exc)))
        except Exception as exc:  # pragma: no cover - defensive guard
            logger.exception(
                "Unexpected error in background task %s-%d",
                self._name_prefix,
                request_id,
            )
            if not cancel_event.is_set() and self.is_current(request_id):
                self._queue.put(
                    TaskOutcome(
                        request_id=request_id,
                        error=f"Unexpected background task error: {exc}",
                    )
                )
        finally:
            with self._lock:
                self._in_flight_count = max(0, self._in_flight_count - 1)
                self._threads.discard(current)


class BackgroundExportRunner:
    """Runs CSV exports off the Tkinter main thread with safe cancellation/shutdown."""

    def __init__(self) -> None:
        self._queue: queue.Queue[TaskOutcome[ExportResult]] = queue.Queue()
        self._lock = threading.Lock()
        self._request_counter = 0
        self._in_flight = False
        self._closed = False
        self._active_cancel: threading.Event | None = None
        self._active_thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._in_flight

    @property
    def is_closed(self) -> bool:
        with self._lock:
            return self._closed

    def start_export(self, work: Callable[[], ExportResult]) -> int | None:
        """Run ``work`` on a daemon thread.

        Raises :class:`ValidationError` if an export is already in progress.
        Returns ``None`` if the runner has already been shut down.
        """
        cancel_event = threading.Event()
        with self._lock:
            if self._closed:
                return None
            if self._in_flight:
                raise ValidationError("A CSV export is already in progress.")
            self._request_counter += 1
            request_id = self._request_counter
            self._in_flight = True
            self._active_cancel = cancel_event

        thread = threading.Thread(
            target=self._run_worker,
            args=(request_id, work, cancel_event),
            name=f"netpulse-export-{request_id}",
            daemon=True,
        )
        with self._lock:
            self._active_thread = thread
        thread.start()
        return request_id

    def poll_results(self) -> list[TaskOutcome[ExportResult]]:
        """Drain completed export outcomes unless the runner is shut down."""
        with self._lock:
            if self._closed:
                self._drain_queue_locked()
                return []
        outcomes: list[TaskOutcome[ExportResult]] = []
        while True:
            try:
                outcome = self._queue.get_nowait()
            except queue.Empty:
                break
            if not outcome.cancelled:
                outcomes.append(outcome)
        return outcomes

    def shutdown(self) -> None:
        """Mark the runner closed, cancel pending delivery, and discard queued results."""
        with self._lock:
            self._closed = True
            if self._active_cancel is not None:
                self._active_cancel.set()
                self._active_cancel = None
            self._drain_queue_locked()

    def wait_idle(self, timeout: float = 2.0) -> bool:
        with self._lock:
            thread = self._active_thread
        if thread is not None:
            thread.join(timeout=timeout)
        return not self.is_running

    def _drain_queue_locked(self) -> None:
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    def _run_worker(
        self,
        request_id: int,
        work: Callable[[], ExportResult],
        cancel_event: threading.Event,
    ) -> None:
        try:
            if cancel_event.is_set() or self.is_closed:
                return
            result = work()
            if cancel_event.is_set() or self.is_closed:
                return
            self._queue.put(TaskOutcome(request_id=request_id, result=result))
        except ExportFileExistsError as exc:
            if not cancel_event.is_set() and not self.is_closed:
                self._queue.put(
                    TaskOutcome(
                        request_id=request_id,
                        error=str(exc),
                        file_exists=True,
                    )
                )
        except NetPulseError as exc:
            if not cancel_event.is_set() and not self.is_closed:
                self._queue.put(TaskOutcome(request_id=request_id, error=str(exc)))
        except Exception as exc:  # pragma: no cover - defensive guard
            logger.exception("Unexpected error during CSV export #%d", request_id)
            if not cancel_event.is_set() and not self.is_closed:
                self._queue.put(
                    TaskOutcome(
                        request_id=request_id,
                        error=f"Unexpected export error: {exc}",
                    )
                )
        finally:
            with self._lock:
                self._in_flight = False
                if self._active_cancel is cancel_event:
                    self._active_cancel = None
