"""Unit tests for M6 background runners, stale-result rejection, and date-range helpers."""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from netpulse.application.errors import ExportFileExistsError
from netpulse.application.export_service import ExportResult
from netpulse.core.errors import ValidationError
from netpulse.gui.controllers import BackgroundExportRunner, LatestTaskRunner
from netpulse.gui.formatters import (
    TIME_RANGE_ALL_TIME,
    TIME_RANGE_CUSTOM,
    TIME_RANGE_LAST_7D,
    TIME_RANGE_LAST_24H,
    TIME_RANGE_LAST_30D,
    format_default_export_filename,
    format_latency_breakdown,
    resolve_time_range,
)


def _poll_until(runner: LatestTaskRunner[str], timeout: float = 2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        outcome = runner.poll_latest()
        if outcome is not None:
            return outcome
        time.sleep(0.01)
    return None


def test_latest_task_runner_discards_stale_slower_result():
    runner: LatestTaskRunner[str] = LatestTaskRunner(name_prefix="test-analytics")
    slow_started = threading.Event()
    release_slow = threading.Event()
    slow_cancel_observed = threading.Event()

    def slow_work(cancel_event: threading.Event) -> str:
        slow_started.set()
        release_slow.wait(timeout=2.0)
        if cancel_event.is_set():
            slow_cancel_observed.set()
        return "stale-old-filter"

    def fast_work(_cancel_event: threading.Event) -> str:
        return "fresh-new-filter"

    old_id = runner.submit(slow_work)
    assert slow_started.wait(timeout=1.0)
    new_id = runner.submit(fast_work)
    assert old_id is not None and new_id is not None and new_id > old_id

    outcome = _poll_until(runner)
    assert outcome is not None
    assert outcome.request_id == new_id
    assert outcome.result == "fresh-new-filter"

    release_slow.set()
    assert runner.wait_idle(timeout=2.0) is True
    assert slow_cancel_observed.is_set() is True
    # Slow task result must never appear after finishing late.
    assert runner.poll_latest() is None


def test_latest_task_runner_shutdown_cancels_and_blocks_future_submissions():
    runner: LatestTaskRunner[str] = LatestTaskRunner(name_prefix="test-shutdown")
    started = threading.Event()
    release = threading.Event()

    def blocked_work(_cancel_event: threading.Event) -> str:
        started.set()
        release.wait(timeout=2.0)
        return "should-never-deliver"

    req_id = runner.submit(blocked_work)
    assert req_id is not None
    assert started.wait(timeout=1.0)

    runner.shutdown()
    assert runner.is_closed is True
    assert runner.submit(lambda _c: "nope") is None

    release.set()
    assert runner.wait_idle(timeout=2.0) is True
    assert runner.poll_latest() is None


def test_background_export_runner_executes_off_main_thread_and_handles_shutdown():
    main_tid = threading.get_ident()
    worker_tid: list[int] = []
    runner = BackgroundExportRunner()

    def _work() -> ExportResult:
        worker_tid.append(threading.get_ident())
        return ExportResult(path=Path("out.csv"), row_count=5, overwritten=False)

    req_id = runner.start_export(_work)
    assert req_id == 1
    assert runner.wait_idle(timeout=2.0) is True
    outcomes = runner.poll_results()
    assert len(outcomes) == 1
    assert outcomes[0].result is not None
    assert outcomes[0].result.row_count == 5
    assert worker_tid[0] != main_tid

    # File-exists error is flagged cleanly on outcome
    runner.start_export(lambda: (_ for _ in ()).throw(ExportFileExistsError("exists")))
    assert runner.wait_idle(timeout=2.0) is True
    outcomes = runner.poll_results()
    assert len(outcomes) == 1
    assert outcomes[0].file_exists is True

    # Shutdown suppresses delivery and blocks new exports
    runner.shutdown()
    assert runner.start_export(_work) is None
    assert runner.poll_results() == []


def test_resolve_time_range_presets_and_custom_bounds():
    ref = datetime(2026, 6, 15, 10, 0, 0, tzinfo=UTC)

    assert resolve_time_range(TIME_RANGE_ALL_TIME, now=ref) == (None, None)
    assert resolve_time_range(TIME_RANGE_LAST_24H, now=ref) == (ref - timedelta(hours=24), ref)
    assert resolve_time_range(TIME_RANGE_LAST_7D, now=ref) == (ref - timedelta(days=7), ref)
    assert resolve_time_range(TIME_RANGE_LAST_30D, now=ref) == (ref - timedelta(days=30), ref)

    since, until = resolve_time_range(
        TIME_RANGE_CUSTOM,
        start_date_text="2026-06-01",
        end_date_text="2026-06-01",
        now=ref,
    )
    assert since is not None and until is not None
    assert until - since == timedelta(days=1)

    with pytest.raises(ValidationError):
        resolve_time_range(TIME_RANGE_CUSTOM, start_date_text="", end_date_text="")
    with pytest.raises(ValidationError):
        resolve_time_range(
            TIME_RANGE_CUSTOM,
            start_date_text="2026-06-10",
            end_date_text="2026-06-05",
        )
    with pytest.raises(ValidationError):
        resolve_time_range(TIME_RANGE_CUSTOM, start_date_text="not-a-date")


def test_analytics_formatting_helpers():
    assert format_latency_breakdown(None, None, None) == "No latency samples"
    assert format_latency_breakdown(4.2, 18.9, 15.0) == "Min 4.2 | Max 18.9 ms | P95 15.0 ms"
    fname = format_default_export_filename(
        "Core Router #1",
        now=datetime(2026, 6, 15, 14, 30, 0, tzinfo=UTC),
    )
    assert fname == "netpulse_core_router_1_20260615_143000.csv"
