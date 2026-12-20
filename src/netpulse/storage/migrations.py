"""Versioned schema migrations.

The schema version is kept in SQLite's ``PRAGMA user_version``, which changes
atomically with the transaction that applies a migration. Each migration runs
in its own transaction: it is applied completely or not at all.

Rules for adding a migration: append a new :class:`Migration` with the next
version number. Never edit or reorder a migration that has been released.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from netpulse.core.errors import MigrationError

if TYPE_CHECKING:
    from netpulse.storage.database import Database

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Migration:
    """One schema change: a version number and the single-statement SQL to run."""

    version: int
    description: str
    statements: tuple[str, ...]


_V1_DEVICES = """
CREATE TABLE devices (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    name             TEXT    NOT NULL COLLATE NOCASE UNIQUE,
    address          TEXT    NOT NULL,
    interval_seconds INTEGER NOT NULL DEFAULT 30 CHECK (interval_seconds >= 1),
    enabled          INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    created_at       TEXT    NOT NULL
)
"""

_V1_RESULTS = """
CREATE TABLE monitoring_results (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id           INTEGER NOT NULL REFERENCES devices (id) ON DELETE CASCADE,
    checked_at          TEXT    NOT NULL,
    status              TEXT    NOT NULL
                        CHECK (status IN ('unknown', 'online', 'degraded', 'offline')),
    latency_ms          REAL    CHECK (latency_ms IS NULL OR latency_ms >= 0),
    packet_loss_percent REAL    CHECK (
                            packet_loss_percent IS NULL
                            OR (packet_loss_percent >= 0 AND packet_loss_percent <= 100)
                        ),
    error_message       TEXT
)
"""

_V1_RESULTS_INDEX = """
CREATE INDEX idx_monitoring_results_device_time
    ON monitoring_results (device_id, checked_at)
"""

# --- Version 2: archive devices instead of deleting them -------------------------------
#
# Goal: deleting a device must never delete its history. SQLite cannot alter a foreign
# key or drop a column-level UNIQUE in place, so both tables are rebuilt:
#   * devices gains ``archived_at`` (NULL = active). Name uniqueness now applies to
#     active devices only (partial unique index), so a deleted device's name can be reused.
#   * monitoring_results changes ON DELETE CASCADE to ON DELETE RESTRICT, so even a raw
#     ``DELETE FROM devices`` cannot remove a device that still has history.
#
# Order matters. The new child table references the *new* parent, and the old child is
# dropped before the old parent. That way no statement here can trigger the old CASCADE
# and delete history. The AUTOINCREMENT counters are carried over so ids are never reused.

_V2_DEVICES = """
CREATE TABLE devices_v2 (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    name             TEXT    NOT NULL COLLATE NOCASE,
    address          TEXT    NOT NULL,
    interval_seconds INTEGER NOT NULL DEFAULT 30 CHECK (interval_seconds >= 1),
    enabled          INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    created_at       TEXT    NOT NULL,
    archived_at      TEXT
)
"""

_V2_COPY_DEVICES = """
INSERT INTO devices_v2 (id, name, address, interval_seconds, enabled, created_at)
SELECT id, name, address, interval_seconds, enabled, created_at FROM devices
"""

_V2_RESULTS = """
CREATE TABLE monitoring_results_v2 (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id           INTEGER NOT NULL REFERENCES devices_v2 (id) ON DELETE RESTRICT,
    checked_at          TEXT    NOT NULL,
    status              TEXT    NOT NULL
                        CHECK (status IN ('unknown', 'online', 'degraded', 'offline')),
    latency_ms          REAL    CHECK (latency_ms IS NULL OR latency_ms >= 0),
    packet_loss_percent REAL    CHECK (
                            packet_loss_percent IS NULL
                            OR (packet_loss_percent >= 0 AND packet_loss_percent <= 100)
                        ),
    error_message       TEXT
)
"""

_V2_COPY_RESULTS = """
INSERT INTO monitoring_results_v2
    (id, device_id, checked_at, status, latency_ms, packet_loss_percent, error_message)
SELECT id, device_id, checked_at, status, latency_ms, packet_loss_percent, error_message
FROM monitoring_results
"""

_V2_CLEAR_SEQUENCES = """
DELETE FROM sqlite_sequence WHERE name IN ('devices_v2', 'monitoring_results_v2')
"""

_V2_CARRY_SEQUENCES = """
INSERT INTO sqlite_sequence (name, seq)
SELECT name || '_v2', seq FROM sqlite_sequence
WHERE name IN ('devices', 'monitoring_results')
"""

_V2_ACTIVE_NAME_INDEX = """
CREATE UNIQUE INDEX uq_devices_active_name ON devices (name) WHERE archived_at IS NULL
"""

MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        version=1,
        description="Create devices and monitoring_results tables",
        statements=(_V1_DEVICES, _V1_RESULTS, _V1_RESULTS_INDEX),
    ),
    Migration(
        version=2,
        description="Archive devices instead of deleting; keep history (ON DELETE RESTRICT)",
        statements=(
            _V2_DEVICES,
            _V2_COPY_DEVICES,
            _V2_RESULTS,
            _V2_COPY_RESULTS,
            _V2_CLEAR_SEQUENCES,
            _V2_CARRY_SEQUENCES,
            "DROP TABLE monitoring_results",
            "DROP TABLE devices",
            "ALTER TABLE devices_v2 RENAME TO devices",
            "ALTER TABLE monitoring_results_v2 RENAME TO monitoring_results",
            _V2_ACTIVE_NAME_INDEX,
            _V1_RESULTS_INDEX,
        ),
    ),
)

LATEST_VERSION: int = MIGRATIONS[-1].version


def validate_migrations(migrations: Sequence[Migration]) -> None:
    """Ensure versions run 1, 2, 3, ... with no gaps or duplicates."""
    if not migrations:
        raise MigrationError("No migrations defined")
    for expected, migration in enumerate(migrations, start=1):
        if migration.version != expected:
            raise MigrationError(
                f"Migrations must be numbered consecutively from 1; "
                f"expected {expected}, found {migration.version}"
            )


def get_schema_version(conn: sqlite3.Connection) -> int:
    """Return the schema version stored in the database (0 for a new database)."""
    row = conn.execute("PRAGMA user_version").fetchone()
    return int(row[0])


def migrate(database: Database, migrations: Sequence[Migration] = MIGRATIONS) -> int:
    """Bring the database up to the newest migration and return its version.

    Raises :class:`MigrationError` if a migration fails (that migration is rolled
    back) or if the database was created by a newer version of NetPulse.
    """
    validate_migrations(migrations)
    target = migrations[-1].version

    for migration in migrations:
        # BEGIN IMMEDIATE takes the write lock first, so the version read below
        # cannot go stale if another process is migrating at the same time.
        with database.transaction() as conn:
            current = get_schema_version(conn)
            if current > target:
                raise MigrationError(
                    f"Database schema version {current} is newer than this version of "
                    f"NetPulse supports ({target}). Please update NetPulse."
                )
            if current >= migration.version:
                continue
            logger.info("Applying migration %d: %s", migration.version, migration.description)
            try:
                for statement in migration.statements:
                    conn.execute(statement)
                # PRAGMA cannot take bound parameters; the value is an int from our own code.
                conn.execute(f"PRAGMA user_version = {int(migration.version)}")
            except sqlite3.Error as exc:
                raise MigrationError(f"Migration {migration.version} failed: {exc}") from exc

    with database.connection() as conn:
        return get_schema_version(conn)
