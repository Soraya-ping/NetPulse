"""Integration tests: deleting a device archives it and keeps its history."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from netpulse.core import (
    ConstraintViolationError,
    Device,
    DeviceNotFoundError,
    DeviceStatus,
    DuplicateDeviceError,
    MonitoringResult,
    ValidationError,
)
from netpulse.storage import Database, DeviceRepository

T0 = datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC)


def result(device_id, offset_seconds=0, latency=10.0):
    return MonitoringResult(
        device_id=device_id,
        checked_at=T0 + timedelta(seconds=offset_seconds),
        status=DeviceStatus.ONLINE,
        latency_ms=latency,
    )


@pytest.fixture
def device_with_history(device_repo, history_repo):
    """An active device with three stored results."""
    stored = device_repo.add(
        Device(name="Router", address="192.168.1.1", interval_seconds=15, enabled=True)
    )
    history_repo.add_many([result(stored.id, i * 60, latency=float(i)) for i in range(3)])
    return stored


class TestDeleteArchives:
    def test_row_is_kept_and_marked_archived(self, device_repo, database, device):
        before = datetime.now(UTC)
        device_repo.delete(device.id)
        with database.connection() as conn:
            row = conn.execute("SELECT * FROM devices WHERE id = ?", (device.id,)).fetchone()
        assert row is not None
        assert row["archived_at"] is not None
        assert before <= datetime.fromisoformat(row["archived_at"]) <= datetime.now(UTC)

    def test_get_hides_archived_by_default(self, device_repo, device):
        device_repo.delete(device.id)
        with pytest.raises(DeviceNotFoundError):
            device_repo.get(device.id)

    def test_get_can_include_archived_with_original_details(self, device_repo, device):
        device_repo.delete(device.id)
        archived = device_repo.get(device.id, include_archived=True)
        assert archived.is_archived
        assert archived.archived_at is not None
        assert (archived.name, archived.address) == (device.name, device.address)
        assert archived.interval_seconds == device.interval_seconds
        assert archived.enabled == device.enabled
        assert archived.created_at == device.created_at
        assert archived.id == device.id

    def test_active_device_has_no_archived_at(self, device_repo, device):
        loaded = device_repo.get(device.id)
        assert loaded.archived_at is None
        assert not loaded.is_archived

    def test_deleting_twice_raises_and_keeps_first_archive_time(self, device_repo, device):
        device_repo.delete(device.id)
        first = device_repo.get(device.id, include_archived=True).archived_at
        with pytest.raises(DeviceNotFoundError):
            device_repo.delete(device.id)
        assert device_repo.get(device.id, include_archived=True).archived_at == first

    def test_deleting_unknown_device_raises(self, device_repo):
        with pytest.raises(DeviceNotFoundError):
            device_repo.delete(999)

    def test_archived_device_cannot_be_updated(self, device_repo, device):
        device_repo.delete(device.id)
        with pytest.raises(DeviceNotFoundError):
            device_repo.update(replace(device, name="Renamed"))
        assert device_repo.get(device.id, include_archived=True).name == device.name

    def test_add_rejects_device_that_is_already_archived(self, device_repo):
        with pytest.raises(ValidationError):
            device_repo.add(Device(name="x", address="1.1.1.1", archived_at=T0))

    def test_archived_state_persists_across_database_handles(self, tmp_path):
        path = tmp_path / "persist.db"
        first = Database(path)
        first.initialize()
        repo = DeviceRepository(first)
        stored = repo.add(Device(name="Router", address="1.1.1.1"))
        repo.delete(stored.id)

        reopened = DeviceRepository(Database(path))
        assert reopened.list_all() == []
        assert reopened.get(stored.id, include_archived=True).is_archived


class TestActiveFiltering:
    @pytest.fixture
    def mixed(self, device_repo):
        active = device_repo.add(Device(name="Active", address="1.1.1.1"))
        paused = device_repo.add(Device(name="Paused", address="2.2.2.2", enabled=False))
        gone = device_repo.add(Device(name="Gone", address="3.3.3.3"))
        device_repo.delete(gone.id)
        return active, paused, gone

    def test_list_all_excludes_archived_by_default(self, device_repo, mixed):
        assert [d.name for d in device_repo.list_all()] == ["Active", "Paused"]

    def test_list_all_can_include_archived(self, device_repo, mixed):
        devices = device_repo.list_all(include_archived=True)
        assert [d.name for d in devices] == ["Active", "Gone", "Paused"]
        assert [d.is_archived for d in devices] == [False, True, False]

    def test_enabled_only_excludes_archived_and_disabled(self, device_repo, mixed):
        assert [d.name for d in device_repo.list_all(enabled_only=True)] == ["Active"]

    def test_enabled_only_never_returns_archived_even_if_asked_to_include(self, device_repo, mixed):
        # The archived device was enabled when deleted; it must still not be monitored.
        listed = device_repo.list_all(enabled_only=True, include_archived=True)
        assert [d.name for d in listed] == ["Active"]


class TestHistoryIsRetained:
    def test_all_results_remain_after_delete(self, device_repo, history_repo, device_with_history):
        before = history_repo.get_history(device_with_history.id)
        device_repo.delete(device_with_history.id)
        assert history_repo.get_history(device_with_history.id) == before
        assert len(before) == 3

    def test_history_queries_still_work_for_archived_device(
        self, device_repo, history_repo, device_with_history
    ):
        device_repo.delete(device_with_history.id)
        device_id = device_with_history.id
        assert history_repo.latest(device_id).latency_ms == 2.0
        window = history_repo.get_history(
            device_id, since=T0 + timedelta(seconds=60), newest_first=False
        )
        assert [r.latency_ms for r in window] == [1.0, 2.0]
        assert len(history_repo.get_history(device_id, limit=1)) == 1

    def test_history_is_identifiable_with_original_device(
        self, device_repo, history_repo, device_with_history
    ):
        device_repo.delete(device_with_history.id)
        for stored in history_repo.get_history(device_with_history.id):
            owner = device_repo.get(stored.device_id, include_archived=True)
            assert (owner.name, owner.address) == ("Router", "192.168.1.1")

    def test_other_devices_history_is_unaffected(
        self, device_repo, history_repo, device_with_history
    ):
        other = device_repo.add(Device(name="Other", address="2.2.2.2"))
        history_repo.add(result(other.id, latency=99.0))
        device_repo.delete(device_with_history.id)
        assert [r.latency_ms for r in history_repo.get_history(other.id)] == [99.0]

    def test_results_row_count_unchanged_in_database(
        self, device_repo, database, device_with_history
    ):
        device_repo.delete(device_with_history.id)
        with database.connection() as conn:
            count = conn.execute("SELECT COUNT(*) FROM monitoring_results").fetchone()[0]
        assert count == 3


class TestReferentialIntegrity:
    def test_raw_hard_delete_of_device_with_history_is_blocked(
        self, database, history_repo, device_with_history
    ):
        with pytest.raises(ConstraintViolationError) as excinfo, database.transaction() as conn:
            conn.execute("DELETE FROM devices WHERE id = ?", (device_with_history.id,))
        assert excinfo.value.kind == "foreign_key"
        assert len(history_repo.get_history(device_with_history.id)) == 3

    def test_foreign_key_is_restrict_not_cascade(self, database):
        with database.connection() as conn:
            fk = conn.execute("PRAGMA foreign_key_list(monitoring_results)").fetchone()
        assert fk["table"] == "devices"
        assert fk["on_delete"] == "RESTRICT"

    def test_results_still_require_an_existing_device(self, history_repo):
        with pytest.raises(DeviceNotFoundError):
            history_repo.add(result(device_id=999))

    def test_ids_are_not_reused_after_archive(self, device_repo, device):
        device_repo.delete(device.id)
        assert device_repo.add(Device(name="New", address="2.2.2.2")).id > device.id


class TestNameReuse:
    def test_name_can_be_reused_after_delete(self, device_repo, history_repo, device_with_history):
        device_repo.delete(device_with_history.id)
        replacement = device_repo.add(Device(name="router", address="10.0.0.1"))
        assert replacement.id != device_with_history.id
        # History stays with the old device; the new one starts empty.
        assert len(history_repo.get_history(device_with_history.id)) == 3
        assert history_repo.get_history(replacement.id) == []
        assert device_repo.get(device_with_history.id, include_archived=True).address == (
            "192.168.1.1"
        )

    def test_duplicate_among_active_devices_is_still_rejected(self, device_repo):
        old = device_repo.add(Device(name="Router", address="1.1.1.1"))
        device_repo.delete(old.id)
        device_repo.add(Device(name="Router", address="2.2.2.2"))
        with pytest.raises(DuplicateDeviceError):
            device_repo.add(Device(name="ROUTER", address="3.3.3.3"))

    def test_many_archived_devices_may_share_a_name(self, device_repo):
        for address in ("1.1.1.1", "2.2.2.2", "3.3.3.3"):
            device_repo.delete(device_repo.add(Device(name="Router", address=address)).id)
        assert len(device_repo.list_all(include_archived=True)) == 3
        assert device_repo.list_all() == []

    def test_can_rename_active_device_to_an_archived_name(self, device_repo):
        gone = device_repo.add(Device(name="Old", address="1.1.1.1"))
        device_repo.delete(gone.id)
        current = device_repo.add(Device(name="Current", address="2.2.2.2"))
        assert device_repo.update(replace(current, name="old")).name == "old"
