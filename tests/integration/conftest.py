"""Fixtures for tests that use a real (temporary) SQLite database file."""

import pytest

from netpulse.core import Device
from netpulse.storage import Database, DeviceRepository, MonitoringHistoryRepository


@pytest.fixture
def database(tmp_path):
    """A freshly migrated database in a per-test temporary folder."""
    db = Database(tmp_path / "netpulse.db")
    db.initialize()
    return db


@pytest.fixture
def device_repo(database):
    return DeviceRepository(database)


@pytest.fixture
def history_repo(database):
    return MonitoringHistoryRepository(database)


@pytest.fixture
def device(device_repo):
    """A stored device that history tests can attach results to."""
    return device_repo.add(Device(name="Router", address="192.168.1.1"))
