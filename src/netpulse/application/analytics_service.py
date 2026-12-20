"""Application service for historical analytics, aggregations, and chart series."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from netpulse.core.errors import ValidationError
from netpulse.core.models import Device, DeviceStatus, MonitoringResult
from netpulse.core.validation import validate_id
from netpulse.storage.device_repository import DeviceRepository
from netpulse.storage.history_repository import MonitoringHistoryRepository

DEFAULT_MAX_CHART_POINTS = 300


def _validate_time_range(since: datetime | None, until: datetime | None) -> None:
    if since is not None and (since.tzinfo is None or since.utcoffset() is None):
        raise ValidationError("since must be timezone-aware")
    if until is not None and (until.tzinfo is None or until.utcoffset() is None):
        raise ValidationError("until must be timezone-aware")
    if since is not None and until is not None and since >= until:
        raise ValidationError("since must be strictly earlier than until")


def _validate_max_points(max_points: int) -> None:
    if isinstance(max_points, bool) or not isinstance(max_points, int) or max_points < 2:
        raise ValidationError(f"max_points must be an integer >= 2, got {max_points!r}")


def _percentile(sorted_values: Sequence[float], pct: float) -> float:
    """Compute linear-interpolated percentile on a non-empty sorted sequence."""
    if len(sorted_values) == 1:
        return sorted_values[0]
    rank = (pct / 100.0) * (len(sorted_values) - 1)
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return sorted_values[lower]
    fraction = rank - lower
    return sorted_values[lower] + (sorted_values[upper] - sorted_values[lower]) * fraction


@dataclass(frozen=True, slots=True)
class TimeSeriesPoint:
    """One chronological point prepared for analytics charts."""

    timestamp: datetime
    status: DeviceStatus
    latency_ms: float | None
    packet_loss_percent: float | None
    availability_value: float | None
    sample_count: int = 1


@dataclass(frozen=True, slots=True)
class AnalyticsSummary:
    """Aggregated availability, latency, and packet loss metrics."""

    total_checks: int
    online_checks: int
    degraded_checks: int
    offline_checks: int
    unknown_checks: int
    known_status_checks: int
    availability_percent: float | None
    latency_sample_count: int
    min_latency_ms: float | None
    avg_latency_ms: float | None
    max_latency_ms: float | None
    p95_latency_ms: float | None
    packet_loss_sample_count: int
    min_packet_loss_percent: float | None
    avg_packet_loss_percent: float | None
    max_packet_loss_percent: float | None
    first_checked_at: datetime | None
    last_checked_at: datetime | None


@dataclass(frozen=True, slots=True)
class DeviceAnalyticsReport:
    """Complete analytics bundle for a device (or fleet) over a time window."""

    device: Device | None
    since: datetime | None
    until: datetime | None
    summary: AnalyticsSummary
    series: tuple[TimeSeriesPoint, ...]
    raw_point_count: int
    displayed_point_count: int
    is_downsampled: bool


def _status_to_availability_value(status: DeviceStatus) -> float | None:
    if status in (DeviceStatus.ONLINE, DeviceStatus.DEGRADED):
        return 100.0
    if status is DeviceStatus.OFFLINE:
        return 0.0
    return None


def _worst_status(statuses: Sequence[DeviceStatus]) -> DeviceStatus:
    priority = {
        DeviceStatus.OFFLINE: 3,
        DeviceStatus.DEGRADED: 2,
        DeviceStatus.ONLINE: 1,
        DeviceStatus.UNKNOWN: 0,
    }
    return max(statuses, key=lambda s: priority[s])


def compute_analytics_summary(results: Sequence[MonitoringResult]) -> AnalyticsSummary:
    """Compute availability, latency, and packet loss metrics from monitoring records.

    Availability formula:
        ``((online_checks + degraded_checks) / known_status_checks) * 100.0``
        where ``known_status_checks = online_checks + degraded_checks + offline_checks``.
        ``UNKNOWN`` records are excluded from the denominator; when
        ``known_status_checks == 0``, ``availability_percent`` is ``None``.

    Latency and packet loss statistics are computed strictly over non-``None``
    measurements so failed/missing samples are never coerced to zero.
    """
    if not results:
        return AnalyticsSummary(
            total_checks=0,
            online_checks=0,
            degraded_checks=0,
            offline_checks=0,
            unknown_checks=0,
            known_status_checks=0,
            availability_percent=None,
            latency_sample_count=0,
            min_latency_ms=None,
            avg_latency_ms=None,
            max_latency_ms=None,
            p95_latency_ms=None,
            packet_loss_sample_count=0,
            min_packet_loss_percent=None,
            avg_packet_loss_percent=None,
            max_packet_loss_percent=None,
            first_checked_at=None,
            last_checked_at=None,
        )

    online = 0
    degraded = 0
    offline = 0
    unknown = 0
    latencies: list[float] = []
    losses: list[float] = []
    first_ts: datetime | None = None
    last_ts: datetime | None = None

    for rec in results:
        if rec.status is DeviceStatus.ONLINE:
            online += 1
        elif rec.status is DeviceStatus.DEGRADED:
            degraded += 1
        elif rec.status is DeviceStatus.OFFLINE:
            offline += 1
        else:
            unknown += 1

        if rec.latency_ms is not None:
            latencies.append(rec.latency_ms)
        if rec.packet_loss_percent is not None:
            losses.append(rec.packet_loss_percent)

        if first_ts is None or rec.checked_at < first_ts:
            first_ts = rec.checked_at
        if last_ts is None or rec.checked_at > last_ts:
            last_ts = rec.checked_at

    known = online + degraded + offline
    availability_percent: float | None = None
    if known > 0:
        availability_percent = ((online + degraded) / known) * 100.0

    min_lat: float | None = None
    avg_lat: float | None = None
    max_lat: float | None = None
    p95_lat: float | None = None
    if latencies:
        sorted_lat = sorted(latencies)
        min_lat = sorted_lat[0]
        max_lat = sorted_lat[-1]
        avg_lat = sum(sorted_lat) / len(sorted_lat)
        p95_lat = _percentile(sorted_lat, 95.0)

    min_loss: float | None = None
    avg_loss: float | None = None
    max_loss: float | None = None
    if losses:
        min_loss = min(losses)
        max_loss = max(losses)
        avg_loss = sum(losses) / len(losses)

    return AnalyticsSummary(
        total_checks=len(results),
        online_checks=online,
        degraded_checks=degraded,
        offline_checks=offline,
        unknown_checks=unknown,
        known_status_checks=known,
        availability_percent=availability_percent,
        latency_sample_count=len(latencies),
        min_latency_ms=min_lat,
        avg_latency_ms=avg_lat,
        max_latency_ms=max_lat,
        p95_latency_ms=p95_lat,
        packet_loss_sample_count=len(losses),
        min_packet_loss_percent=min_loss,
        avg_packet_loss_percent=avg_loss,
        max_packet_loss_percent=max_loss,
        first_checked_at=first_ts,
        last_checked_at=last_ts,
    )


def build_time_series(
    results: Sequence[MonitoringResult],
    *,
    max_points: int = DEFAULT_MAX_CHART_POINTS,
) -> tuple[tuple[TimeSeriesPoint, ...], bool]:
    """Convert chronological results into chart points, downsampling when needed.

    Input records are sorted chronologically (oldest first) before conversion.
    When ``len(results) <= max_points``, every point is returned verbatim.
    When ``len(results) > max_points``, records are partitioned into
    ``max_points`` contiguous buckets (preserving exact first and last points)
    and aggregated by mean latency, mean packet loss, availability percentage
    within the bucket, and worst observed status.
    """
    _validate_max_points(max_points)
    if not results:
        return (), False

    ordered = sorted(results, key=lambda r: (r.checked_at, r.id or 0))
    total = len(ordered)

    if total <= max_points:
        points = tuple(
            TimeSeriesPoint(
                timestamp=rec.checked_at,
                status=rec.status,
                latency_ms=rec.latency_ms,
                packet_loss_percent=rec.packet_loss_percent,
                availability_value=_status_to_availability_value(rec.status),
                sample_count=1,
            )
            for rec in ordered
        )
        return points, False

    def _aggregate_bucket(bucket: Sequence[MonitoringResult]) -> TimeSeriesPoint:
        lat_vals = [r.latency_ms for r in bucket if r.latency_ms is not None]
        loss_vals = [r.packet_loss_percent for r in bucket if r.packet_loss_percent is not None]
        avail_vals = [
            val for r in bucket if (val := _status_to_availability_value(r.status)) is not None
        ]
        mid_ts = bucket[len(bucket) // 2].checked_at
        return TimeSeriesPoint(
            timestamp=mid_ts,
            status=_worst_status([r.status for r in bucket]),
            latency_ms=(sum(lat_vals) / len(lat_vals)) if lat_vals else None,
            packet_loss_percent=(sum(loss_vals) / len(loss_vals)) if loss_vals else None,
            availability_value=(sum(avail_vals) / len(avail_vals)) if avail_vals else None,
            sample_count=len(bucket),
        )

    # Preserve the exact first and last points, bucket the interior into max_points - 2 buckets.
    first_rec = ordered[0]
    last_rec = ordered[-1]
    interior = ordered[1:-1]
    interior_buckets = max_points - 2

    downsampled: list[TimeSeriesPoint] = [
        TimeSeriesPoint(
            timestamp=first_rec.checked_at,
            status=first_rec.status,
            latency_ms=first_rec.latency_ms,
            packet_loss_percent=first_rec.packet_loss_percent,
            availability_value=_status_to_availability_value(first_rec.status),
            sample_count=1,
        )
    ]

    if interior_buckets > 0 and interior:
        bucket_size = len(interior) / interior_buckets
        for i in range(interior_buckets):
            start = int(round(i * bucket_size))
            end = int(round((i + 1) * bucket_size))
            if end <= start:
                end = min(start + 1, len(interior))
            bucket = interior[start:end]
            if bucket:
                downsampled.append(_aggregate_bucket(bucket))

    downsampled.append(
        TimeSeriesPoint(
            timestamp=last_rec.checked_at,
            status=last_rec.status,
            latency_ms=last_rec.latency_ms,
            packet_loss_percent=last_rec.packet_loss_percent,
            availability_value=_status_to_availability_value(last_rec.status),
            sample_count=1,
        )
    )
    return tuple(downsampled), True


class AnalyticsService:
    """Computes historical analytics and downsampled chart series from SQLite."""

    def __init__(
        self,
        history_repo: MonitoringHistoryRepository,
        device_repo: DeviceRepository,
    ) -> None:
        self._history_repo = history_repo
        self._device_repo = device_repo

    def get_device_analytics(
        self,
        device_id: int,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
        max_points: int = DEFAULT_MAX_CHART_POINTS,
    ) -> DeviceAnalyticsReport:
        """Compute analytics and chart series for one device (active or archived)."""
        validate_id(device_id, "device_id")
        _validate_time_range(since, until)
        _validate_max_points(max_points)

        device = self._device_repo.get(device_id, include_archived=True)
        results = self._history_repo.get_history(
            device_id,
            since=since,
            until=until,
            newest_first=False,
        )
        summary = compute_analytics_summary(results)
        series, is_downsampled = build_time_series(results, max_points=max_points)

        return DeviceAnalyticsReport(
            device=device,
            since=since.astimezone(UTC) if since is not None else None,
            until=until.astimezone(UTC) if until is not None else None,
            summary=summary,
            series=series,
            raw_point_count=len(results),
            displayed_point_count=len(series),
            is_downsampled=is_downsampled,
        )

    def get_overall_analytics(
        self,
        *,
        include_archived: bool = False,
        since: datetime | None = None,
        until: datetime | None = None,
        max_points: int = DEFAULT_MAX_CHART_POINTS,
    ) -> DeviceAnalyticsReport:
        """Compute combined analytics across all (or active) devices."""
        _validate_time_range(since, until)
        _validate_max_points(max_points)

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
                    newest_first=False,
                )
            )
        combined.sort(key=lambda r: (r.checked_at, r.id or 0))
        summary = compute_analytics_summary(combined)
        series, is_downsampled = build_time_series(combined, max_points=max_points)

        return DeviceAnalyticsReport(
            device=None,
            since=since.astimezone(UTC) if since is not None else None,
            until=until.astimezone(UTC) if until is not None else None,
            summary=summary,
            series=series,
            raw_point_count=len(combined),
            displayed_point_count=len(series),
            is_downsampled=is_downsampled,
        )
