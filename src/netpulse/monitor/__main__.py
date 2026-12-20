"""Manual background monitoring from the command line.

Usage (PowerShell or any shell)::

    python -m netpulse.monitor --duration 15
    python -m netpulse.monitor --db path/to/netpulse.db --device-id 1 --duration 10

Exit codes: 0 = ran and stopped cleanly, 1 = no active enabled devices or
storage error, 2 = invalid input.
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from netpulse.checks.connectivity import ConnectivityChecker
from netpulse.checks.ping import DEFAULT_ATTEMPTS, DEFAULT_TIMEOUT_SECONDS
from netpulse.config.settings import ensure_data_dir
from netpulse.core.errors import DeviceNotFoundError, StorageError, ValidationError
from netpulse.monitor.events import DEFAULT_EVENT_QUEUE_SIZE, MonitorEvent, MonitorEventKind
from netpulse.monitor.manager import MonitorManager
from netpulse.monitor.worker import TargetChecker
from netpulse.storage.database import Database
from netpulse.storage.device_repository import DeviceRepository
from netpulse.storage.history_repository import MonitoringHistoryRepository

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_INVALID_INPUT = 2


def format_event(event: MonitorEvent) -> str:
    """Return an ASCII-only single-line summary of a :class:`MonitorEvent`."""
    ts = event.timestamp.strftime("%Y-%m-%d %H:%M:%S UTC")
    prefix = f"[{ts}] device={event.device_id} gen={event.generation} {event.kind.value.upper()}"

    if event.kind is MonitorEventKind.CHECK_COMPLETED and event.result is not None:
        status = event.result.status.value.upper()
        if event.result.latency_ms is not None:
            latency = f"{event.result.latency_ms:g}ms"
        elif (
            event.connectivity_result is not None
            and event.connectivity_result.latency_below_ms is not None
        ):
            latency = f"<{event.connectivity_result.latency_below_ms:g}ms"
        else:
            latency = "n/a"
        loss = (
            "n/a"
            if event.result.packet_loss_percent is None
            else f"{event.result.packet_loss_percent:g}%"
        )
        return f"{prefix} status={status} latency={latency} loss={loss}"

    if event.kind is MonitorEventKind.STATUS_CHANGED:
        prev = event.previous_status.value.upper() if event.previous_status else "UNKNOWN"
        curr = event.current_status.value.upper() if event.current_status else "UNKNOWN"
        return f"{prefix} {prev} -> {curr}"

    if event.kind is MonitorEventKind.WORKER_ERROR and event.error_message:
        return f"{prefix} error={event.error_message}"

    return prefix


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m netpulse.monitor",
        description="Run the NetPulse background monitoring engine from the command line.",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=None,
        help="Path to the SQLite database file (defaults to the NetPulse user data dir)",
    )
    parser.add_argument(
        "--device-id",
        dest="device_ids",
        action="append",
        type=int,
        default=None,
        help="Monitor only the specified active device ID (repeatable)",
    )
    parser.add_argument(
        "--duration",
        type=float,
        default=None,
        help="Run for this many seconds, then stop cleanly (default: until Ctrl+C)",
    )
    parser.add_argument(
        "-n",
        "--attempts",
        type=int,
        default=DEFAULT_ATTEMPTS,
        help="Ping attempts per check (1-10)",
    )
    parser.add_argument(
        "-t",
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT_SECONDS,
        help="Seconds to wait for each ping reply (1-30)",
    )
    parser.add_argument(
        "--queue-size",
        type=int,
        default=DEFAULT_EVENT_QUEUE_SIZE,
        help="Maximum buffered events in the bounded event queue",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    checker_factory: Callable[..., TargetChecker] = ConnectivityChecker,
) -> int:
    args = build_parser().parse_args(argv)

    if args.duration is not None and (not math.isfinite(args.duration) or args.duration <= 0):
        print("Invalid input: --duration must be a finite number > 0", file=sys.stderr)
        return EXIT_INVALID_INPUT

    try:
        checker = checker_factory(attempts=args.attempts, timeout_seconds=args.timeout)
        db_path = args.db if args.db is not None else ensure_data_dir() / "netpulse.db"
        database = Database(db_path)
        database.initialize()
        device_repo = DeviceRepository(database)
        history_repo = MonitoringHistoryRepository(database)
        manager = MonitorManager(
            device_repo,
            history_repo,
            checker,
            event_queue_size=args.queue_size,
        )
    except ValidationError as exc:
        print(f"Invalid input: {exc}", file=sys.stderr)
        return EXIT_INVALID_INPUT
    except StorageError as exc:
        print(f"Database error: {exc}", file=sys.stderr)
        return EXIT_ERROR

    try:
        if args.device_ids:
            started_ids: list[int] = []
            for device_id in args.device_ids:
                if manager.start_device(device_id):
                    started_ids.append(device_id)
        else:
            started_ids = manager.start_all()
    except ValidationError as exc:
        manager.stop_all()
        print(f"Invalid input: {exc}", file=sys.stderr)
        return EXIT_INVALID_INPUT
    except (DeviceNotFoundError, StorageError) as exc:
        manager.stop_all()
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_ERROR

    if not started_ids:
        manager.stop_all()
        print("No active enabled devices found to monitor.", file=sys.stderr)
        return EXIT_ERROR

    print(f"Monitoring {len(started_ids)} device(s): {', '.join(str(i) for i in started_ids)}")
    deadline = None if args.duration is None else time.monotonic() + args.duration

    try:
        while True:
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                poll_timeout = min(0.2, remaining)
            else:
                poll_timeout = 0.2

            event = manager.event_queue.get(timeout=poll_timeout)
            if event is not None:
                print(format_event(event))
    except KeyboardInterrupt:
        print("Stopping monitor...")
    finally:
        manager.stop_all()
        for event in manager.event_queue.drain():
            print(format_event(event))

    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
