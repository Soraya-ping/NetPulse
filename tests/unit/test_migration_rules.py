"""Unit tests for migration definitions (no database needed)."""

import pytest

from netpulse.core import MigrationError
from netpulse.storage.migrations import LATEST_VERSION, MIGRATIONS, Migration, validate_migrations


def test_shipped_migrations_are_valid():
    validate_migrations(MIGRATIONS)
    assert LATEST_VERSION == len(MIGRATIONS)


def test_every_shipped_migration_has_sql():
    for migration in MIGRATIONS:
        assert migration.statements
        assert migration.description


def test_empty_list_rejected():
    with pytest.raises(MigrationError):
        validate_migrations(())


@pytest.mark.parametrize(
    "versions",
    [(2,), (1, 3), (1, 1), (0, 1), (2, 1)],
)
def test_non_consecutive_versions_rejected(versions):
    migrations = [Migration(v, "x", ("SELECT 1",)) for v in versions]
    with pytest.raises(MigrationError):
        validate_migrations(migrations)
