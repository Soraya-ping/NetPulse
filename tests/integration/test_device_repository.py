"""Integration tests: device CRUD against a temporary database."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from netpulse.core import (
    Device,
    DeviceNotFoundError,
    DeviceStatus,
    DuplicateDeviceError,
    MonitoringResult,
    ValidationError,
)
from netpulse.storage import Database, DeviceRepository


class TestAdd:
    def test_assigns_id_and_created_at(self, device_repo):
        before = datetime.now(UTC)
        stored = device_repo.add(Device(name="Router", address="192.168.1.1"))
        assert stored.id == 1
        assert before <= stored.created_at <= datetime.now(UTC)

    def test_ids_increase(self, device_repo):
        first = device_repo.add(Device(name="a", address="1.1.1.1"))
        second = device_repo.add(Device(name="b", address="2.2.2.2"))
        assert second.id == first.id + 1

    def test_round_trip_preserves_all_fields(self, device_repo):
        created = datetime(2026, 5, 6, 7, 8, 9, 123456, tzinfo=UTC)
        stored = device_repo.add(
            Device(
                name="NAS",
                address="nas.local",
                interval_seconds=120,
                enabled=False,
                created_at=created,
            )
        )
        loaded = device_repo.get(stored.id)
        assert loaded == stored
        assert loaded.created_at == created
        assert loaded.enabled is False
        assert loaded.interval_seconds == 120

    def test_rejects_device_that_already_has_an_id(self, device_repo):
        with pytest.raises(ValidationError):
            device_repo.add(Device(name="a", address="1.1.1.1", id=5))

    def test_duplicate_name_rejected_case_insensitively(self, device_repo):
        device_repo.add(Device(name="Router", address="1.1.1.1"))
        with pytest.raises(DuplicateDeviceError):
            device_repo.add(Device(name="rOUTER", address="2.2.2.2"))
        assert len(device_repo.list_all()) == 1

    def test_same_address_allowed_for_different_names(self, device_repo):
        device_repo.add(Device(name="a", address="1.1.1.1"))
        device_repo.add(Device(name="b", address="1.1.1.1"))
        assert len(device_repo.list_all()) == 2

    def test_sql_metacharacters_are_stored_literally(self, device_repo, database):
        nasty = "x'); DROP TABLE devices;--"
        stored = device_repo.add(Device(name=nasty, address="1.1.1.1"))
        assert device_repo.get(stored.id).name == nasty
        assert len(device_repo.list_all()) == 1  # table still exists and holds the row


class TestGetAndList:
    def test_get_missing_raises(self, device_repo):
        with pytest.raises(DeviceNotFoundError):
            device_repo.get(42)

    def test_list_empty(self, device_repo):
        assert device_repo.list_all() == []

    def test_list_ordered_by_name_ignoring_case(self, device_repo):
        for name in ["charlie", "Alpha", "bravo"]:
            device_repo.add(Device(name=name, address="1.1.1.1"))
        assert [d.name for d in device_repo.list_all()] == ["Alpha", "bravo", "charlie"]

    def test_enabled_only_filter(self, device_repo):
        device_repo.add(Device(name="on", address="1.1.1.1", enabled=True))
        device_repo.add(Device(name="off", address="2.2.2.2", enabled=False))
        assert [d.name for d in device_repo.list_all(enabled_only=True)] == ["on"]
        assert len(device_repo.list_all()) == 2


class TestUpdate:
    def test_updates_fields_and_keeps_id_and_created_at(self, device_repo):
        stored = device_repo.add(Device(name="old", address="1.1.1.1"))
        updated = device_repo.update(
            replace(stored, name="new", address="9.9.9.9", interval_seconds=5, enabled=False)
        )
        assert updated.id == stored.id
        assert updated.created_at == stored.created_at
        assert (updated.name, updated.address) == ("new", "9.9.9.9")
        assert updated.interval_seconds == 5
        assert updated.enabled is False
        assert device_repo.get(stored.id) == updated

    def test_update_ignores_caller_supplied_created_at(self, device_repo):
        stored = device_repo.add(Device(name="a", address="1.1.1.1"))
        forged = replace(stored, created_at=datetime(2000, 1, 1, tzinfo=UTC))
        assert device_repo.update(forged).created_at == stored.created_at

    def test_requires_id(self, device_repo):
        with pytest.raises(ValidationError):
            device_repo.update(Device(name="a", address="1.1.1.1"))

    def test_unknown_id_raises(self, device_repo):
        with pytest.raises(DeviceNotFoundError):
            device_repo.update(Device(name="a", address="1.1.1.1", id=99))

    def test_duplicate_name_rejected_and_original_unchanged(self, device_repo):
        device_repo.add(Device(name="taken", address="1.1.1.1"))
        other = device_repo.add(Device(name="other", address="2.2.2.2"))
        with pytest.raises(DuplicateDeviceError):
            device_repo.update(replace(other, name="TAKEN", address="3.3.3.3"))
        assert device_repo.get(other.id).name == "other"
        assert device_repo.get(other.id).address == "2.2.2.2"

    def test_can_change_own_name_case(self, device_repo):
        stored = device_repo.add(Device(name="router", address="1.1.1.1"))
        assert device_repo.update(replace(stored, name="ROUTER")).name == "ROUTER"


class TestDelete:
    def test_removes_device(self, device_repo):
        stored = device_repo.add(Device(name="a", address="1.1.1.1"))
        device_repo.delete(stored.id)
        assert device_repo.list_all() == []
        with pytest.raises(DeviceNotFoundError):
            device_repo.get(stored.id)

    def test_missing_raises(self, device_repo):
        with pytest.raises(DeviceNotFoundError):
            device_repo.delete(7)

    def test_only_target_is_removed(self, device_repo):
        keep = device_repo.add(Device(name="keep", address="1.1.1.1"))
        gone = device_repo.add(Device(name="gone", address="2.2.2.2"))
        device_repo.delete(gone.id)
        assert device_repo.list_all() == [keep]

    def test_keeps_history_instead_of_cascading(self, device_repo, history_repo, device):
        # M1 originally cascaded the delete to history; history is now preserved.
        other = device_repo.add(Device(name="other", address="2.2.2.2"))
        when = datetime(2026, 1, 1, tzinfo=UTC)
        history_repo.add(MonitoringResult(device.id, when, DeviceStatus.ONLINE, latency_ms=1))
        history_repo.add(MonitoringResult(other.id, when, DeviceStatus.ONLINE, latency_ms=2))

        device_repo.delete(device.id)

        assert len(history_repo.get_history(device.id)) == 1
        assert len(history_repo.get_history(other.id)) == 1

    def test_id_is_not_reused_after_delete(self, device_repo):
        first = device_repo.add(Device(name="a", address="1.1.1.1"))
        device_repo.delete(first.id)
        second = device_repo.add(Device(name="b", address="2.2.2.2"))
        assert second.id > first.id


def test_devices_persist_across_database_handles(tmp_path):
    path = tmp_path / "persist.db"
    first = Database(path)
    first.initialize()
    DeviceRepository(first).add(Device(name="Router", address="192.168.1.1"))

    reopened = Database(path)
    reopened.initialize()
    assert [d.name for d in DeviceRepository(reopened).list_all()] == ["Router"]
