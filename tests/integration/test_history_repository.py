"""Integration tests: saving and retrieving monitoring results."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from netpulse.core import (
    Device,
    DeviceNotFoundError,
    DeviceStatus,
    MonitoringResult,
    ValidationError,
)

T0 = datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC)


def make(device_id, offset_seconds=0, status=DeviceStatus.ONLINE, latency=10.0, **kwargs):
    return MonitoringResult(
        device_id=device_id,
        checked_at=T0 + timedelta(seconds=offset_seconds),
        status=status,
        latency_ms=latency,
        **kwargs,
    )


class TestAdd:
    def test_assigns_id(self, history_repo, device):
        stored = history_repo.add(make(device.id))
        assert stored.id == 1

    def test_round_trip_all_fields(self, history_repo, device):
        original = MonitoringResult(
            device_id=device.id,
            checked_at=datetime(2026, 12, 18, 12, 0, 0, 123456, tzinfo=UTC),
            status=DeviceStatus.DEGRADED,
            latency_ms=123.456,
            packet_loss_percent=25.0,
            error_message="2 of 8 packets lost",
        )
        stored = history_repo.add(original)
        loaded = history_repo.get_history(device.id)[0]
        assert loaded == stored
        assert loaded.status is DeviceStatus.DEGRADED
        assert loaded.latency_ms == 123.456
        assert loaded.packet_loss_percent == 25.0
        assert loaded.error_message == "2 of 8 packets lost"
        assert loaded.checked_at == original.checked_at

    def test_offline_result_with_no_latency(self, history_repo, device):
        history_repo.add(
            MonitoringResult(
                device_id=device.id,
                checked_at=T0,
                status=DeviceStatus.OFFLINE,
                error_message="Request timed out",
            )
        )
        loaded = history_repo.latest(device.id)
        assert loaded.status is DeviceStatus.OFFLINE
        assert loaded.latency_ms is None
        assert loaded.packet_loss_percent is None

    def test_non_utc_timestamp_comes_back_as_same_instant_in_utc(self, history_repo, device):
        tz = timezone(timedelta(hours=8))
        history_repo.add(
            MonitoringResult(
                device_id=device.id,
                checked_at=datetime(2026, 12, 18, 20, 0, tzinfo=tz),
                status=DeviceStatus.ONLINE,
            )
        )
        loaded = history_repo.latest(device.id)
        assert loaded.checked_at == T0
        assert loaded.checked_at.utcoffset() == timedelta(0)

    def test_unknown_device_raises(self, history_repo):
        with pytest.raises(DeviceNotFoundError):
            history_repo.add(make(device_id=999))

    def test_rejects_result_that_already_has_an_id(self, history_repo, device):
        with pytest.raises(ValidationError):
            history_repo.add(make(device.id, id=3))


class TestAddMany:
    def test_stores_all_and_returns_ids_in_order(self, history_repo, device):
        stored = history_repo.add_many([make(device.id, i) for i in range(3)])
        assert [r.id for r in stored] == [1, 2, 3]
        assert len(history_repo.get_history(device.id)) == 3

    def test_empty_input(self, history_repo):
        assert history_repo.add_many([]) == []

    def test_is_atomic_when_one_result_is_invalid(self, history_repo, device):
        batch = [make(device.id, 0), make(device.id, 1), make(device_id=999, offset_seconds=2)]
        with pytest.raises(DeviceNotFoundError):
            history_repo.add_many(batch)
        assert history_repo.get_history(device.id) == []

    def test_is_atomic_when_a_result_already_has_an_id(self, history_repo, device):
        with pytest.raises(ValidationError):
            history_repo.add_many([make(device.id, 0), make(device.id, 1, id=9)])
        assert history_repo.get_history(device.id) == []


class TestGetHistory:
    @pytest.fixture
    def five(self, history_repo, device):
        return history_repo.add_many([make(device.id, i * 60, latency=float(i)) for i in range(5)])

    def test_newest_first_by_default(self, history_repo, device, five):
        latencies = [r.latency_ms for r in history_repo.get_history(device.id)]
        assert latencies == [4.0, 3.0, 2.0, 1.0, 0.0]

    def test_oldest_first(self, history_repo, device, five):
        latencies = [r.latency_ms for r in history_repo.get_history(device.id, newest_first=False)]
        assert latencies == [0.0, 1.0, 2.0, 3.0, 4.0]

    def test_since_is_inclusive_and_until_is_exclusive(self, history_repo, device, five):
        rows = history_repo.get_history(
            device.id,
            since=T0 + timedelta(seconds=60),
            until=T0 + timedelta(seconds=240),
            newest_first=False,
        )
        assert [r.latency_ms for r in rows] == [1.0, 2.0, 3.0]

    def test_since_only(self, history_repo, device, five):
        rows = history_repo.get_history(device.id, since=T0 + timedelta(seconds=180))
        assert [r.latency_ms for r in rows] == [4.0, 3.0]

    def test_until_only(self, history_repo, device, five):
        rows = history_repo.get_history(device.id, until=T0 + timedelta(seconds=120))
        assert [r.latency_ms for r in rows] == [1.0, 0.0]

    def test_range_accepts_non_utc_bounds(self, history_repo, device, five):
        tz = timezone(timedelta(hours=8))
        since = (T0 + timedelta(seconds=120)).astimezone(tz)
        rows = history_repo.get_history(device.id, since=since)
        assert [r.latency_ms for r in rows] == [4.0, 3.0, 2.0]

    def test_limit_returns_newest_n(self, history_repo, device, five):
        rows = history_repo.get_history(device.id, limit=2)
        assert [r.latency_ms for r in rows] == [4.0, 3.0]

    def test_limit_with_oldest_first(self, history_repo, device, five):
        rows = history_repo.get_history(device.id, limit=2, newest_first=False)
        assert [r.latency_ms for r in rows] == [0.0, 1.0]

    @pytest.mark.parametrize("limit", [0, -1, 1.5, True])
    def test_invalid_limit(self, history_repo, device, limit):
        with pytest.raises(ValidationError):
            history_repo.get_history(device.id, limit=limit)

    def test_naive_bounds_rejected(self, history_repo, device):
        with pytest.raises(ValidationError):
            history_repo.get_history(device.id, since=datetime(2026, 1, 1))
        with pytest.raises(ValidationError):
            history_repo.get_history(device.id, until=datetime(2026, 1, 1))

    def test_only_returns_requested_device(self, history_repo, device_repo, device, five):
        other = device_repo.add(Device(name="Other", address="2.2.2.2"))
        history_repo.add(make(other.id, 0, latency=99.0))
        assert len(history_repo.get_history(device.id)) == 5
        assert [r.latency_ms for r in history_repo.get_history(other.id)] == [99.0]

    def test_unknown_device_has_empty_history(self, history_repo):
        assert history_repo.get_history(12345) == []

    def test_identical_timestamps_ordered_by_insertion(self, history_repo, device):
        history_repo.add_many([make(device.id, 0, latency=1.0), make(device.id, 0, latency=2.0)])
        assert [r.latency_ms for r in history_repo.get_history(device.id)] == [2.0, 1.0]
        oldest = history_repo.get_history(device.id, newest_first=False)
        assert [r.latency_ms for r in oldest] == [1.0, 2.0]

    def test_sub_second_ordering(self, history_repo, device):
        base = T0
        history_repo.add(MonitoringResult(device.id, base + timedelta(microseconds=50), "online"))
        history_repo.add(MonitoringResult(device.id, base + timedelta(microseconds=5), "online"))
        rows = history_repo.get_history(device.id, newest_first=False)
        assert [r.checked_at.microsecond for r in rows] == [5, 50]


class TestLatest:
    def test_returns_newest_by_check_time_not_insert_order(self, history_repo, device):
        history_repo.add(make(device.id, 100, latency=2.0))
        history_repo.add(make(device.id, 0, latency=1.0))  # inserted later, but older
        assert history_repo.latest(device.id).latency_ms == 2.0

    def test_none_when_no_history(self, history_repo, device):
        assert history_repo.latest(device.id) is None

    def test_none_for_unknown_device(self, history_repo):
        assert history_repo.latest(404) is None
