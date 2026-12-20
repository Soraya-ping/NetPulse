"""Saving and retrieving monitoring results."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from typing import NoReturn

from netpulse.core.errors import (
    ConstraintViolationError,
    DeviceNotFoundError,
    StorageError,
    ValidationError,
)
from netpulse.core.models import MonitoringResult
from netpulse.core.validation import validate_id
from netpulse.storage.database import Database
from netpulse.storage.timestamps import from_db_timestamp, to_db_timestamp

_COLUMNS = "id, device_id, checked_at, status, latency_ms, packet_loss_percent, error_message"


def _row_to_result(row: sqlite3.Row) -> MonitoringResult:
    return MonitoringResult(
        id=row["id"],
        device_id=row["device_id"],
        checked_at=from_db_timestamp(row["checked_at"]),
        status=row["status"],
        latency_ms=row["latency_ms"],
        packet_loss_percent=row["packet_loss_percent"],
        error_message=row["error_message"],
    )


def _insert(conn: sqlite3.Connection, result: MonitoringResult) -> int:
    """Insert one result using ``conn`` (which must be in a transaction)."""
    if result.id is not None:
        raise ValidationError("A new result must not have an id")
    cursor = conn.execute(
        "INSERT INTO monitoring_results "
        "(device_id, checked_at, status, latency_ms, packet_loss_percent, error_message) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (
            result.device_id,
            to_db_timestamp(result.checked_at),
            result.status.value,
            result.latency_ms,
            result.packet_loss_percent,
            result.error_message,
        ),
    )
    if cursor.lastrowid is None:
        raise StorageError("SQLite did not return an id for the new result")
    return cursor.lastrowid


def _raise_for_constraint(exc: ConstraintViolationError) -> NoReturn:
    """Map a foreign-key violation to 'device not found'; otherwise re-raise."""
    if exc.kind == "foreign_key":
        raise DeviceNotFoundError("Cannot save result: device does not exist") from exc
    raise exc


class MonitoringHistoryRepository:
    """Stores and retrieves :class:`MonitoringResult` records."""

    def __init__(self, database: Database) -> None:
        self._db = database

    def add(self, result: MonitoringResult) -> MonitoringResult:
        """Store one result and return it with its ``id`` set.

        Raises :class:`DeviceNotFoundError` if ``result.device_id`` does not exist.
        """
        try:
            with self._db.transaction() as conn:
                new_id = _insert(conn, result)
        except ConstraintViolationError as exc:
            _raise_for_constraint(exc)
        return replace(result, id=new_id)

    def add_many(self, results: Sequence[MonitoringResult]) -> list[MonitoringResult]:
        """Store several results in a single transaction (all or nothing).

        Returns the stored results, in order, with ids set.
        """
        if not results:
            return []
        stored: list[MonitoringResult] = []
        try:
            with self._db.transaction() as conn:
                for result in results:
                    stored.append(replace(result, id=_insert(conn, result)))
        except ConstraintViolationError as exc:
            _raise_for_constraint(exc)
        return stored

    def get_history(
        self,
        device_id: int,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int | None = None,
        newest_first: bool = True,
    ) -> list[MonitoringResult]:
        """Return results for one device.

        ``since`` is inclusive and ``until`` is exclusive; both must be timezone-aware.
        Results are ordered by time (ties broken by id). An unknown device
        simply has no history, so an empty list is returned. History of archived
        (deleted) devices stays available here.
        """
        validate_id(device_id, "device_id")
        if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int)):
            raise ValidationError("limit must be an integer or None")
        if limit is not None and limit < 1:
            raise ValidationError("limit must be at least 1")

        clauses = ["device_id = ?"]
        params: list[object] = [device_id]
        if since is not None:
            clauses.append("checked_at >= ?")
            params.append(to_db_timestamp(since))
        if until is not None:
            clauses.append("checked_at < ?")
            params.append(to_db_timestamp(until))

        # Only fixed SQL fragments are joined here; every value is a bound parameter.
        direction = "DESC" if newest_first else "ASC"
        sql = (
            f"SELECT {_COLUMNS} FROM monitoring_results WHERE {' AND '.join(clauses)} "
            f"ORDER BY checked_at {direction}, id {direction}"
        )
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)

        with self._db.connection() as conn:
            return [_row_to_result(row) for row in conn.execute(sql, params).fetchall()]

    def latest(self, device_id: int) -> MonitoringResult | None:
        """Return the most recent result for a device, or ``None`` if there is none."""
        history = self.get_history(device_id, limit=1)
        return history[0] if history else None
