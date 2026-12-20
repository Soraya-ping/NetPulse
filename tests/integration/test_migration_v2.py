"""Integration tests: upgrading a real version-1 database to version 2 with data in it."""

import pytest

from netpulse.core import ConstraintViolationError, Device, MigrationError
from netpulse.storage import LATEST_VERSION, Database, DeviceRepository, migrate
from netpulse.storage.migrations import MIGRATIONS, get_schema_version

V1_ONLY = MIGRATIONS[:1]
NOW = "2026-06-01T00:00:00.000000+00:00"


def rows(db, sql):
    with db.connection() as conn:
        return [tuple(r) for r in conn.execute(sql).fetchall()]


def seed_v1(db):
    """Create a genuine v1 database: 3 devices (one deleted, leaving an id gap) + results."""
    migrate(db, V1_ONLY)
    with db.transaction() as conn:
        for name, address in [("alpha", "1.1.1.1"), ("beta", "2.2.2.2"), ("gamma", "3.3.3.3")]:
            conn.execute(
                "INSERT INTO devices (name, address, interval_seconds, enabled, created_at) "
                "VALUES (?, ?, 20, 1, ?)",
                (name, address, NOW),
            )
        for device_id, latency in [(1, 5.0), (1, 6.0), (2, 7.0), (3, 8.0)]:
            conn.execute(
                "INSERT INTO monitoring_results (device_id, checked_at, status, latency_ms) "
                "VALUES (?, ?, 'online', ?)",
                (device_id, NOW, latency),
            )
    # In v1 this cascades, removing gamma and its result. Counters stay at 3 / 4.
    with db.transaction() as conn:
        conn.execute("DELETE FROM devices WHERE id = 3")


@pytest.fixture
def v1_db(tmp_path):
    db = Database(tmp_path / "v1.db")
    seed_v1(db)
    return db


DEVICE_COLS = "id, name, address, interval_seconds, enabled, created_at"
RESULT_COLS = "id, device_id, checked_at, status, latency_ms, packet_loss_percent, error_message"


def devices_snapshot(db):
    return rows(db, f"SELECT {DEVICE_COLS} FROM devices ORDER BY id")


def results_snapshot(db):
    return rows(db, f"SELECT {RESULT_COLS} FROM monitoring_results ORDER BY id")


def test_fixture_really_is_version_one(v1_db):
    with v1_db.connection() as conn:
        assert get_schema_version(conn) == 1
        fk = conn.execute("PRAGMA foreign_key_list(monitoring_results)").fetchone()
    assert fk["on_delete"] == "CASCADE"


def test_upgrade_reaches_latest_version(v1_db):
    assert migrate(v1_db) == LATEST_VERSION == 2


def test_upgrade_preserves_every_row(v1_db):
    devices_before = devices_snapshot(v1_db)
    results_before = results_snapshot(v1_db)
    assert len(devices_before) == 2
    assert len(results_before) == 3

    migrate(v1_db)

    assert devices_snapshot(v1_db) == devices_before
    assert results_snapshot(v1_db) == results_before


def test_existing_devices_become_active(v1_db):
    migrate(v1_db)
    assert rows(v1_db, "SELECT archived_at FROM devices") == [(None,), (None,)]
    assert [d.name for d in DeviceRepository(v1_db).list_all()] == ["alpha", "beta"]


def test_upgraded_foreign_key_is_restrict_and_points_at_devices(v1_db):
    migrate(v1_db)
    with v1_db.connection() as conn:
        fks = conn.execute("PRAGMA foreign_key_list(monitoring_results)").fetchall()
    assert len(fks) == 1
    assert fks[0]["table"] == "devices"
    assert fks[0]["from"] == "device_id"
    assert fks[0]["on_delete"] == "RESTRICT"


def test_upgraded_database_blocks_hard_delete_of_device_with_history(v1_db):
    migrate(v1_db)
    with pytest.raises(ConstraintViolationError) as excinfo, v1_db.transaction() as conn:
        conn.execute("DELETE FROM devices WHERE id = 1")
    assert excinfo.value.kind == "foreign_key"
    assert rows(v1_db, "SELECT COUNT(*) FROM monitoring_results WHERE device_id = 1") == [(2,)]


def test_autoincrement_counters_survive_so_ids_are_not_reused(v1_db):
    migrate(v1_db)
    repo = DeviceRepository(v1_db)
    assert repo.add(Device(name="delta", address="4.4.4.4")).id == 4  # 3 was deleted in v1
    with v1_db.transaction() as conn:
        cursor = conn.execute(
            "INSERT INTO monitoring_results (device_id, checked_at, status) "
            "VALUES (1, ?, 'online')",
            (NOW,),
        )
    assert cursor.lastrowid == 5  # results counter reached 4 before the upgrade


def test_upgraded_database_passes_sqlite_integrity_checks(v1_db):
    migrate(v1_db)
    assert rows(v1_db, "PRAGMA foreign_key_check") == []
    assert rows(v1_db, "PRAGMA integrity_check") == [("ok",)]


def test_upgraded_schema_matches_a_fresh_database(v1_db, tmp_path):
    migrate(v1_db)
    fresh = Database(tmp_path / "fresh.db")
    fresh.initialize()

    for table in ("devices", "monitoring_results"):
        assert rows(v1_db, f"PRAGMA table_info({table})") == rows(
            fresh, f"PRAGMA table_info({table})"
        )
        assert rows(v1_db, f"PRAGMA foreign_key_list({table})") == rows(
            fresh, f"PRAGMA foreign_key_list({table})"
        )
        names_upgraded = {r[1] for r in rows(v1_db, f"PRAGMA index_list({table})")}
        names_fresh = {r[1] for r in rows(fresh, f"PRAGMA index_list({table})")}
        assert names_upgraded == names_fresh
    assert "uq_devices_active_name" in {r[1] for r in rows(fresh, "PRAGMA index_list(devices)")}


def test_name_uniqueness_only_applies_to_active_devices(v1_db):
    migrate(v1_db)
    insert = (
        "INSERT INTO devices (name, address, created_at, archived_at) VALUES (?, '9.9.9.9', ?, ?)"
    )
    with v1_db.transaction() as conn:
        conn.execute(insert, ("ALPHA", NOW, NOW))  # archived duplicate of active "alpha": allowed
    with pytest.raises(ConstraintViolationError) as excinfo, v1_db.transaction() as conn:
        conn.execute(insert, ("ALPHA", NOW, None))  # second *active* "alpha": rejected
    assert excinfo.value.kind == "unique"


def test_upgrade_is_idempotent(v1_db):
    migrate(v1_db)
    before = results_snapshot(v1_db)
    assert migrate(v1_db) == LATEST_VERSION
    assert results_snapshot(v1_db) == before


def test_failed_upgrade_leaves_version_one_database_intact(v1_db):
    # A leftover table with the migration's temporary name makes the upgrade fail midway.
    with v1_db.transaction() as conn:
        conn.execute("CREATE TABLE devices_v2 (x INTEGER)")
    devices_before = devices_snapshot(v1_db)
    results_before = results_snapshot(v1_db)

    with pytest.raises(MigrationError, match="Migration 2 failed"):
        migrate(v1_db)

    with v1_db.connection() as conn:
        assert get_schema_version(conn) == 1
        fk = conn.execute("PRAGMA foreign_key_list(monitoring_results)").fetchone()
    assert fk["on_delete"] == "CASCADE"
    assert devices_snapshot(v1_db) == devices_before
    assert results_snapshot(v1_db) == results_before
    assert rows(v1_db, "SELECT name FROM sqlite_master WHERE name = 'monitoring_results_v2'") == []
