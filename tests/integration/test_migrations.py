"""Integration tests: applying, upgrading and rolling back migrations."""

import pytest

from netpulse.core import MigrationError
from netpulse.storage import LATEST_VERSION, Database, Migration, migrate
from netpulse.storage.migrations import get_schema_version

V1 = Migration(1, "create notes", ("CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT)",))
V2 = Migration(2, "add pinned", ("ALTER TABLE notes ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0",))


def table_names(db):
    with db.connection() as conn:
        rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {row["name"] for row in rows}


def column_names(db, table):
    with db.connection() as conn:
        return [row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()]


def schema_version(db):
    with db.connection() as conn:
        return get_schema_version(conn)


def test_new_database_starts_at_version_zero(tmp_path):
    db = Database(tmp_path / "x.db")
    with db.connection() as conn:
        assert get_schema_version(conn) == 0


def test_real_schema_is_created(database):
    assert {"devices", "monitoring_results"} <= table_names(database)
    assert column_names(database, "devices") == [
        "id",
        "name",
        "address",
        "interval_seconds",
        "enabled",
        "created_at",
        "archived_at",
    ]
    assert column_names(database, "monitoring_results") == [
        "id",
        "device_id",
        "checked_at",
        "status",
        "latency_ms",
        "packet_loss_percent",
        "error_message",
    ]
    with database.connection() as conn:
        indexes = {r["name"] for r in conn.execute("PRAGMA index_list(monitoring_results)")}
    assert "idx_monitoring_results_device_time" in indexes


def test_migrate_returns_current_version_and_is_idempotent(database):
    assert migrate(database) == LATEST_VERSION
    assert migrate(database) == LATEST_VERSION


def test_rerunning_migrations_preserves_data(database):
    with database.transaction() as conn:
        conn.execute(
            "INSERT INTO devices (name, address, created_at) "
            "VALUES ('a', '1.1.1.1', '2026-01-01T00:00:00+00:00')"
        )
    migrate(database)
    with database.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM devices").fetchone()[0] == 1


def test_upgrade_applies_only_new_migrations_and_keeps_data(tmp_path):
    db = Database(tmp_path / "x.db")
    assert migrate(db, [V1]) == 1
    with db.transaction() as conn:
        conn.execute("INSERT INTO notes (body) VALUES ('keep me')")

    assert migrate(db, [V1, V2]) == 2
    assert column_names(db, "notes") == ["id", "body", "pinned"]
    with db.connection() as conn:
        row = conn.execute("SELECT body, pinned FROM notes").fetchone()
    assert (row["body"], row["pinned"]) == ("keep me", 0)


def test_failed_migration_is_rolled_back_and_earlier_ones_kept(tmp_path):
    db = Database(tmp_path / "x.db")
    bad = Migration(
        2,
        "broken",
        ("CREATE TABLE half_done (x INTEGER)", "THIS IS NOT SQL"),
    )
    with pytest.raises(MigrationError, match="Migration 2 failed"):
        migrate(db, [V1, bad])
    assert schema_version(db) == 1
    assert "notes" in table_names(db)
    assert "half_done" not in table_names(db)


def test_failed_migration_can_be_retried_after_fix(tmp_path):
    db = Database(tmp_path / "x.db")
    bad = Migration(2, "broken", ("THIS IS NOT SQL",))
    with pytest.raises(MigrationError):
        migrate(db, [V1, bad])
    assert migrate(db, [V1, V2]) == 2


def test_database_from_newer_version_is_refused(tmp_path):
    db = Database(tmp_path / "x.db")
    with db.transaction() as conn:
        conn.execute(f"PRAGMA user_version = {LATEST_VERSION + 5}")
    with pytest.raises(MigrationError, match="newer"):
        db.initialize()
    assert schema_version(db) == LATEST_VERSION + 5  # untouched


def test_invalid_migration_list_is_rejected_before_touching_database(tmp_path):
    db = Database(tmp_path / "x.db")
    with pytest.raises(MigrationError):
        migrate(db, [V2])
    assert not db.path.exists() or schema_version(db) == 0
