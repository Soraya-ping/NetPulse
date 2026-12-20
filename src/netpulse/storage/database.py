"""SQLite connection management and transactions.

There is no global connection. A :class:`Database` only remembers a file path;
every ``connection()`` or ``transaction()`` call opens a fresh connection and
closes it afterwards. That keeps each connection confined to one thread, which
the monitoring workers and the GUI will rely on later.
"""

from __future__ import annotations

import logging
import math
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from netpulse.core.errors import ConstraintViolationError, StorageError, ValidationError
from netpulse.storage.migrations import migrate

logger = logging.getLogger(__name__)

_CONSTRAINT_KINDS = {
    "SQLITE_CONSTRAINT_UNIQUE": "unique",
    "SQLITE_CONSTRAINT_PRIMARYKEY": "unique",
    "SQLITE_CONSTRAINT_FOREIGNKEY": "foreign_key",
    "SQLITE_CONSTRAINT_CHECK": "check",
    "SQLITE_CONSTRAINT_NOTNULL": "not_null",
}


def translate_sqlite_error(exc: sqlite3.Error) -> StorageError:
    """Convert a ``sqlite3`` exception into the matching NetPulse exception."""
    if isinstance(exc, sqlite3.IntegrityError):
        name = getattr(exc, "sqlite_errorname", "")
        kind = _CONSTRAINT_KINDS.get(name, "other")
        # A blocked ON DELETE RESTRICT is reported as SQLITE_CONSTRAINT_TRIGGER, but it is a
        # foreign-key violation (NetPulse defines no triggers of its own).
        if name == "SQLITE_CONSTRAINT_TRIGGER" and "FOREIGN KEY" in str(exc):
            kind = "foreign_key"
        return ConstraintViolationError(f"Database constraint violated: {exc}", kind=kind)
    return StorageError(f"Database error: {exc}")


class Database:
    """A handle to a SQLite database file.

    ``path`` may be a ``str`` or ``pathlib.Path`` (Windows paths such as
    ``C:\\Users\\me\\AppData\\Local\\NetPulse\\netpulse.db`` are fine). In-memory
    databases are not supported because each operation uses its own connection.

    ``timeout_seconds`` is how long a connection waits for a lock held by
    another connection. It must be a finite number >= 0 (0 means do not wait).
    """

    def __init__(self, path: str | os.PathLike[str], *, timeout_seconds: float = 5.0) -> None:
        raw = os.fspath(path)
        if not raw.strip() or raw.strip() == ":memory:":
            raise ValidationError("Database path must be a file path (':memory:' is not supported)")
        self._path = Path(raw)
        self._timeout_seconds = self._validate_timeout(timeout_seconds)

    @staticmethod
    def _validate_timeout(value: object) -> float:
        """Return ``value`` as a float if it is a finite, non-negative number."""
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValidationError(f"timeout_seconds must be a number, got {value!r}")
        try:
            timeout = float(value)
        except OverflowError:
            raise ValidationError("timeout_seconds is too large") from None
        if not math.isfinite(timeout) or timeout < 0:
            raise ValidationError(f"timeout_seconds must be a finite number >= 0, got {value!r}")
        return timeout

    @property
    def path(self) -> Path:
        """Location of the database file."""
        return self._path

    def initialize(self) -> None:
        """Create the parent folder and database file if needed, then apply migrations."""
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise StorageError(f"Cannot create database folder {self._path.parent}: {exc}") from exc

        with self.connection() as conn:
            mode = str(conn.execute("PRAGMA journal_mode = WAL").fetchone()[0]).lower()
        if mode != "wal":
            logger.warning("SQLite WAL mode unavailable for %s (using %s)", self._path, mode)

        version = migrate(self)
        logger.info("Database ready at %s (schema version %d)", self._path, version)

    def _open(self) -> sqlite3.Connection:
        """Open a configured connection. Autocommit mode; transactions are explicit."""
        try:
            conn = sqlite3.connect(str(self._path), timeout=self._timeout_seconds)
        except sqlite3.Error as exc:
            raise StorageError(f"Cannot open database {self._path}: {exc}") from exc
        try:
            conn.isolation_level = None
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
        except sqlite3.Error as exc:
            conn.close()
            raise StorageError(f"Cannot configure database {self._path}: {exc}") from exc
        return conn

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        """Yield a connection for reads or single statements; always closed on exit.

        ``sqlite3`` errors raised inside the block are re-raised as
        :class:`StorageError` (or :class:`ConstraintViolationError`).
        """
        conn = self._open()
        try:
            yield conn
        except sqlite3.Error as exc:
            raise translate_sqlite_error(exc) from exc
        finally:
            conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Yield a connection inside a write transaction.

        Commits when the block finishes; rolls back if it raises. ``BEGIN
        IMMEDIATE`` is used so lock contention shows up at the start (and is
        retried for ``timeout_seconds``) rather than at commit time.
        """
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                conn.execute("COMMIT")
            except BaseException:
                self._rollback(conn)
                raise

    @staticmethod
    def _rollback(conn: sqlite3.Connection) -> None:
        """Roll back an open transaction, never masking the original error."""
        if not conn.in_transaction:
            return
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            logger.exception("Rollback failed")
