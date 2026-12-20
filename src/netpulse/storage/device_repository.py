"""CRUD operations for devices.

Deleting a device *archives* it (soft delete): the row stays in the database with
``archived_at`` set, so its monitoring history keeps pointing at a real device
and stays identifiable by the original name and address.
"""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from datetime import UTC, datetime

from netpulse.core.errors import (
    ConstraintViolationError,
    DeviceNotFoundError,
    DuplicateDeviceError,
    StorageError,
    ValidationError,
)
from netpulse.core.models import Device
from netpulse.core.validation import validate_id
from netpulse.storage.database import Database
from netpulse.storage.timestamps import from_db_timestamp, to_db_timestamp

_COLUMNS = "id, name, address, interval_seconds, enabled, created_at, archived_at"

_SELECT_ACTIVE_BY_ID = f"SELECT {_COLUMNS} FROM devices WHERE id = ? AND archived_at IS NULL"
_SELECT_ANY_BY_ID = f"SELECT {_COLUMNS} FROM devices WHERE id = ?"

_LIST_ACTIVE = f"SELECT {_COLUMNS} FROM devices WHERE archived_at IS NULL ORDER BY name, id"
_LIST_ENABLED = (
    f"SELECT {_COLUMNS} FROM devices WHERE archived_at IS NULL AND enabled = 1 ORDER BY name, id"
)
_LIST_EVERYTHING = f"SELECT {_COLUMNS} FROM devices ORDER BY name, id"


def _row_to_device(row: sqlite3.Row) -> Device:
    archived_at = row["archived_at"]
    return Device(
        id=row["id"],
        name=row["name"],
        address=row["address"],
        interval_seconds=row["interval_seconds"],
        enabled=bool(row["enabled"]),
        created_at=from_db_timestamp(row["created_at"]),
        archived_at=None if archived_at is None else from_db_timestamp(archived_at),
    )


def _duplicate_name_error(name: str, cause: ConstraintViolationError) -> DuplicateDeviceError:
    error = DuplicateDeviceError(f"A device named {name!r} already exists")
    error.__cause__ = cause
    return error


def _select_by_id(conn: sqlite3.Connection, device_id: int, *, include_archived: bool) -> Device:
    sql = _SELECT_ANY_BY_ID if include_archived else _SELECT_ACTIVE_BY_ID
    row = conn.execute(sql, (device_id,)).fetchone()
    if row is None:
        raise DeviceNotFoundError(f"Device {device_id} not found")
    return _row_to_device(row)


class DeviceRepository:
    """Stores and retrieves :class:`Device` records.

    Every method runs in its own connection/transaction, so a failed call never
    leaves partial changes behind. A device is *active* until it is deleted;
    after that it is *archived*. Device names must be unique among active
    devices (case-insensitive); an archived device's name can be reused.
    """

    def __init__(self, database: Database) -> None:
        self._db = database

    def add(self, device: Device) -> Device:
        """Insert a new device and return it with ``id`` and ``created_at`` set.

        Raises :class:`ValidationError` if the device already has an id or is
        archived, and :class:`DuplicateDeviceError` if an active device already
        uses the name (case-insensitive).
        """
        if device.id is not None:
            raise ValidationError("A new device must not have an id; use update() instead")
        if device.archived_at is not None:
            raise ValidationError("A new device cannot be archived")
        created_at = device.created_at or datetime.now(UTC)
        try:
            with self._db.transaction() as conn:
                cursor = conn.execute(
                    "INSERT INTO devices (name, address, interval_seconds, enabled, created_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        device.name,
                        device.address,
                        device.interval_seconds,
                        int(device.enabled),
                        to_db_timestamp(created_at),
                    ),
                )
                new_id = cursor.lastrowid
        except ConstraintViolationError as exc:
            if exc.kind == "unique":
                raise _duplicate_name_error(device.name, exc) from exc
            raise
        if new_id is None:
            raise StorageError("SQLite did not return an id for the new device")
        return replace(device, id=new_id, created_at=created_at)

    def get(self, device_id: int, *, include_archived: bool = False) -> Device:
        """Return the device with ``device_id``.

        Archived devices are reported as not found unless ``include_archived`` is
        true; use that to look up the original name and address behind old history.
        Raises :class:`ValidationError` for an invalid id and
        :class:`DeviceNotFoundError` if there is no matching device.
        """
        validate_id(device_id, "device_id")
        with self._db.connection() as conn:
            return _select_by_id(conn, device_id, include_archived=include_archived)

    def list_all(
        self, *, enabled_only: bool = False, include_archived: bool = False
    ) -> list[Device]:
        """Return devices ordered by name (case-insensitive).

        By default only active devices are returned. ``include_archived=True`` adds
        archived ones (check ``Device.is_archived``). ``enabled_only=True`` returns
        only active devices that are enabled for monitoring; archived devices are
        never included then, whatever ``include_archived`` says.
        """
        if enabled_only:
            sql = _LIST_ENABLED
        elif include_archived:
            sql = _LIST_EVERYTHING
        else:
            sql = _LIST_ACTIVE
        with self._db.connection() as conn:
            return [_row_to_device(row) for row in conn.execute(sql).fetchall()]

    def update(self, device: Device) -> Device:
        """Update an active device (matched by ``id``) and return the stored row.

        ``created_at`` and ``archived_at`` are never changed. Raises
        :class:`ValidationError` without an id, :class:`DeviceNotFoundError` for an
        unknown or archived device and :class:`DuplicateDeviceError` if the new name
        belongs to another active device.
        """
        if device.id is None:
            raise ValidationError("Cannot update a device without an id")
        try:
            with self._db.transaction() as conn:
                cursor = conn.execute(
                    "UPDATE devices SET name = ?, address = ?, interval_seconds = ?, enabled = ? "
                    "WHERE id = ? AND archived_at IS NULL",
                    (
                        device.name,
                        device.address,
                        device.interval_seconds,
                        int(device.enabled),
                        device.id,
                    ),
                )
                if cursor.rowcount == 0:
                    raise DeviceNotFoundError(f"Device {device.id} not found")
                return _select_by_id(conn, device.id, include_archived=False)
        except ConstraintViolationError as exc:
            if exc.kind == "unique":
                raise _duplicate_name_error(device.name, exc) from exc
            raise

    def delete(self, device_id: int) -> None:
        """Delete a device by archiving it; its monitoring history is kept.

        The device disappears from normal listings and from monitoring, but its row
        (name, address, settings) and all its results stay in the database. Raises
        :class:`ValidationError` for an invalid id and :class:`DeviceNotFoundError`
        if the device does not exist or is already archived.
        """
        validate_id(device_id, "device_id")
        with self._db.transaction() as conn:
            cursor = conn.execute(
                "UPDATE devices SET archived_at = ? WHERE id = ? AND archived_at IS NULL",
                (to_db_timestamp(datetime.now(UTC)), device_id),
            )
            if cursor.rowcount == 0:
                raise DeviceNotFoundError(f"Device {device_id} not found")
