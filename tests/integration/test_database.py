"""Integration tests: connection management, transactions and error handling."""

import sqlite3

import pytest

from netpulse.core import ConstraintViolationError, StorageError, ValidationError
from netpulse.storage import LATEST_VERSION, Database
from netpulse.storage.migrations import get_schema_version

INSERT_DEVICE = (
    "INSERT INTO devices (name, address, created_at) VALUES (?, ?, '2026-01-01T00:00:00+00:00')"
)


def count_devices(db):
    with db.connection() as conn:
        return conn.execute("SELECT COUNT(*) FROM devices").fetchone()[0]


class TestPathsAndInitialize:
    def test_initialize_creates_file_folders_and_schema(self, tmp_path):
        db = Database(tmp_path / "a" / "b" / "netpulse.db")
        db.initialize()
        assert db.path.is_file()
        with db.connection() as conn:
            assert get_schema_version(conn) == LATEST_VERSION

    def test_accepts_string_path(self, tmp_path):
        db = Database(str(tmp_path / "netpulse.db"))
        db.initialize()
        assert db.path.exists()

    def test_path_with_spaces_and_unicode(self, tmp_path):
        db = Database(tmp_path / "My Docs" / "网络 monitor ünï" / "net pulse.db")
        db.initialize()
        with db.transaction() as conn:
            conn.execute(INSERT_DEVICE, ("a", "b"))
        assert count_devices(db) == 1

    @pytest.mark.parametrize("bad", ["", "   ", ":memory:"])
    def test_rejects_non_file_paths(self, bad):
        with pytest.raises(ValidationError):
            Database(bad)

    def test_open_failure_raises_storage_error(self, tmp_path):
        db = Database(tmp_path / "missing_folder" / "netpulse.db")  # never initialized
        with pytest.raises(StorageError), db.connection():
            pass

    def test_initialize_fails_cleanly_when_folder_is_a_file(self, tmp_path):
        blocker = tmp_path / "blocker"
        blocker.write_text("not a folder")
        with pytest.raises(StorageError):
            Database(blocker / "netpulse.db").initialize()

    def test_initialize_is_repeatable(self, database):
        database.initialize()
        with database.connection() as conn:
            assert get_schema_version(conn) == LATEST_VERSION


class TestConnectionSettings:
    def test_foreign_keys_enabled_on_every_connection(self, database):
        for _ in range(2):
            with database.connection() as conn:
                assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1

    def test_wal_mode_enabled(self, database):
        with database.connection() as conn:
            assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"

    def test_rows_support_column_names(self, database):
        with database.connection() as conn:
            row = conn.execute("SELECT 1 AS one").fetchone()
        assert row["one"] == 1

    def test_connection_is_closed_after_block(self, database):
        with database.connection() as conn:
            pass
        with pytest.raises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")

    def test_connection_closed_even_after_error(self, database):
        with pytest.raises(StorageError), database.connection() as conn:
            conn.execute("SELECT * FROM no_such_table")
        with pytest.raises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")

    def test_each_call_gets_its_own_connection(self, database):
        with database.connection() as first, database.connection() as second:
            assert first is not second


class TestTransactions:
    def test_commit_on_success(self, database):
        with database.transaction() as conn:
            conn.execute(INSERT_DEVICE, ("a", "1.1.1.1"))
        assert count_devices(database) == 1

    def test_rollback_on_exception(self, database):
        with pytest.raises(RuntimeError), database.transaction() as conn:
            conn.execute(INSERT_DEVICE, ("a", "1.1.1.1"))
            raise RuntimeError("boom")
        assert count_devices(database) == 0

    def test_rollback_covers_every_statement(self, database):
        with pytest.raises(ConstraintViolationError), database.transaction() as conn:
            conn.execute(INSERT_DEVICE, ("a", "1.1.1.1"))
            conn.execute(INSERT_DEVICE, ("A", "2.2.2.2"))  # duplicate name, NOCASE
        assert count_devices(database) == 0

    def test_uncommitted_changes_invisible_to_other_connections(self, database):
        with database.transaction() as conn:
            conn.execute(INSERT_DEVICE, ("a", "1.1.1.1"))
            assert count_devices(database) == 0  # other connection sees old state
        assert count_devices(database) == 1

    def test_data_visible_to_a_second_database_handle(self, database):
        with database.transaction() as conn:
            conn.execute(INSERT_DEVICE, ("a", "1.1.1.1"))
        assert count_devices(Database(database.path)) == 1

    def test_databases_do_not_share_state(self, tmp_path):
        first = Database(tmp_path / "one.db")
        second = Database(tmp_path / "two.db")
        first.initialize()
        second.initialize()
        with first.transaction() as conn:
            conn.execute(INSERT_DEVICE, ("a", "1.1.1.1"))
        assert count_devices(first) == 1
        assert count_devices(second) == 0

    def test_lock_contention_raises_storage_error(self, tmp_path):
        db = Database(tmp_path / "netpulse.db", timeout_seconds=0.05)
        db.initialize()
        with db.transaction():  # holds the write lock
            with pytest.raises(StorageError, match="locked"), db.transaction():
                pass


class TestErrorTranslation:
    def test_sql_error_becomes_storage_error_with_cause(self, database):
        with pytest.raises(StorageError) as excinfo, database.connection() as conn:
            conn.execute("SELECT * FROM no_such_table")
        assert isinstance(excinfo.value.__cause__, sqlite3.OperationalError)

    def test_unique_violation(self, database):
        with database.transaction() as conn:
            conn.execute(INSERT_DEVICE, ("a", "1.1.1.1"))
        with pytest.raises(ConstraintViolationError) as excinfo, database.transaction() as conn:
            conn.execute(INSERT_DEVICE, ("a", "2.2.2.2"))
        assert excinfo.value.kind == "unique"

    def test_foreign_key_violation(self, database):
        with pytest.raises(ConstraintViolationError) as excinfo, database.transaction() as conn:
            conn.execute(
                "INSERT INTO monitoring_results (device_id, checked_at, status) "
                "VALUES (999, '2026-01-01T00:00:00+00:00', 'online')"
            )
        assert excinfo.value.kind == "foreign_key"

    def test_check_violation(self, database):
        with database.transaction() as conn:
            conn.execute(INSERT_DEVICE, ("a", "1.1.1.1"))
        with pytest.raises(ConstraintViolationError) as excinfo, database.transaction() as conn:
            conn.execute(
                "INSERT INTO monitoring_results (device_id, checked_at, status) "
                "VALUES (1, '2026-01-01T00:00:00+00:00', 'bogus')"
            )
        assert excinfo.value.kind == "check"

    def test_not_null_violation(self, database):
        with pytest.raises(ConstraintViolationError) as excinfo, database.transaction() as conn:
            conn.execute("INSERT INTO devices (name, created_at) VALUES ('a', 'x')")
        assert excinfo.value.kind == "not_null"
