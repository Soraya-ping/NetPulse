"""Application service for safe CSV export of monitoring history."""

from __future__ import annotations

import csv
import os
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from netpulse.application.errors import ExportError, ExportFileExistsError
from netpulse.core.errors import ValidationError
from netpulse.core.models import Device, MonitoringResult
from netpulse.core.validation import validate_id
from netpulse.storage.device_repository import DeviceRepository
from netpulse.storage.history_repository import MonitoringHistoryRepository

CSV_COLUMNS: tuple[str, ...] = (
    "result_id",
    "device_id",
    "device_name",
    "device_address",
    "device_archived",
    "checked_at_utc",
    "status",
    "latency_ms",
    "packet_loss_percent",
    "error_message",
)


def _validate_time_range(since: datetime | None, until: datetime | None) -> None:
    if since is not None and (since.tzinfo is None or since.utcoffset() is None):
        raise ValidationError("since must be timezone-aware")
    if until is not None and (until.tzinfo is None or until.utcoffset() is None):
        raise ValidationError("until must be timezone-aware")
    if since is not None and until is not None and since >= until:
        raise ValidationError("since must be strictly earlier than until")


def _format_float(value: float | None) -> str:
    if value is None:
        return ""
    return f"{value:.3f}".rstrip("0").rstrip(".")


@dataclass(frozen=True, slots=True)
class ExportResult:
    """Metadata returned after a successful CSV export."""

    path: Path
    row_count: int
    overwritten: bool


class ExportService:
    """Exports monitoring history to CSV with overwrite protection and atomic writes."""

    def __init__(
        self,
        history_repo: MonitoringHistoryRepository,
        device_repo: DeviceRepository,
    ) -> None:
        self._history_repo = history_repo
        self._device_repo = device_repo

    def export_device_history_csv(
        self,
        device_id: int,
        destination: str | os.PathLike[str],
        *,
        since: datetime | None = None,
        until: datetime | None = None,
        newest_first: bool = False,
        overwrite: bool = False,
    ) -> ExportResult:
        """Export monitoring history for a single device (active or archived) to CSV."""
        validate_id(device_id, "device_id")
        _validate_time_range(since, until)
        target_path, existed = self._prepare_destination(destination, overwrite=overwrite)

        device = self._device_repo.get(device_id, include_archived=True)
        results = self._history_repo.get_history(
            device_id,
            since=since,
            until=until,
            newest_first=newest_first,
        )
        device_map = {device_id: device}
        self._write_csv_atomic(target_path, results, device_map)
        return ExportResult(path=target_path, row_count=len(results), overwritten=existed)

    def export_all_history_csv(
        self,
        destination: str | os.PathLike[str],
        *,
        include_archived: bool = True,
        since: datetime | None = None,
        until: datetime | None = None,
        newest_first: bool = False,
        overwrite: bool = False,
    ) -> ExportResult:
        """Export combined monitoring history across devices to CSV."""
        _validate_time_range(since, until)
        target_path, existed = self._prepare_destination(destination, overwrite=overwrite)

        devices = self._device_repo.list_all(include_archived=include_archived)
        device_map: dict[int, Device] = {}
        combined: list[MonitoringResult] = []
        for device in devices:
            if device.id is None:
                continue
            device_map[device.id] = device
            combined.extend(
                self._history_repo.get_history(
                    device.id,
                    since=since,
                    until=until,
                    newest_first=newest_first,
                )
            )

        combined.sort(key=lambda r: (r.checked_at, r.id or 0), reverse=newest_first)
        self._write_csv_atomic(target_path, combined, device_map)
        return ExportResult(path=target_path, row_count=len(combined), overwritten=existed)

    @staticmethod
    def _prepare_destination(
        destination: str | os.PathLike[str],
        *,
        overwrite: bool,
    ) -> tuple[Path, bool]:
        if isinstance(destination, str) and not destination.strip():
            raise ValidationError("Export destination path must not be empty")
        path = Path(destination)
        if not str(path).strip():
            raise ValidationError("Export destination path must not be empty")
        if path.exists():
            if path.is_dir():
                raise ExportError(f"Export destination is a directory, not a file: {path}")
            if not overwrite:
                raise ExportFileExistsError(
                    f"Export file already exists: {path}. Confirm overwrite to replace it."
                )
            return path, True
        return path, False

    @staticmethod
    def _write_csv_atomic(
        target_path: Path,
        results: list[MonitoringResult],
        device_map: dict[int, Device],
    ) -> None:
        temp_path: Path | None = None
        try:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            fd, raw_temp = tempfile.mkstemp(
                prefix=".netpulse-export-",
                suffix=".tmp",
                dir=str(target_path.parent),
            )
            temp_path = Path(raw_temp)
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(CSV_COLUMNS)
                for rec in results:
                    dev = device_map.get(rec.device_id)
                    writer.writerow(
                        (
                            "" if rec.id is None else str(rec.id),
                            str(rec.device_id),
                            dev.name if dev is not None else f"Device #{rec.device_id}",
                            dev.address if dev is not None else "",
                            "true" if (dev is not None and dev.is_archived) else "false",
                            rec.checked_at.astimezone(UTC).isoformat(),
                            rec.status.value,
                            _format_float(rec.latency_ms),
                            _format_float(rec.packet_loss_percent),
                            rec.error_message or "",
                        )
                    )
            os.replace(temp_path, target_path)
            temp_path = None
        except OSError as exc:
            raise ExportError(f"Failed to write CSV export to {target_path}: {exc}") from exc
        finally:
            if temp_path is not None and temp_path.exists():
                try:
                    temp_path.unlink()
                except OSError:
                    pass
