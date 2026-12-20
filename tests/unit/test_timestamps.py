"""Unit tests for timestamp encoding used by the storage layer."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from netpulse.core import StorageError, ValidationError
from netpulse.storage.timestamps import from_db_timestamp, to_db_timestamp


def test_fixed_width_utc_format():
    text = to_db_timestamp(datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC))
    assert text == "2026-12-18T12:00:00.000000+00:00"


def test_round_trip_keeps_microseconds():
    original = datetime(2026, 12, 18, 12, 34, 56, 789012, tzinfo=UTC)
    assert from_db_timestamp(to_db_timestamp(original)) == original


def test_non_utc_input_is_converted():
    tz = timezone(timedelta(hours=8))
    text = to_db_timestamp(datetime(2026, 12, 18, 20, 0, tzinfo=tz))
    assert text == "2026-12-18T12:00:00.000000+00:00"


def test_text_order_matches_time_order():
    earlier = to_db_timestamp(datetime(2026, 1, 1, 0, 0, 0, 5, tzinfo=UTC))
    later = to_db_timestamp(datetime(2026, 1, 1, 0, 0, 0, 50, tzinfo=UTC))
    assert earlier < later


def test_naive_datetime_rejected():
    with pytest.raises(ValidationError):
        to_db_timestamp(datetime(2026, 1, 1))


def test_non_datetime_rejected():
    with pytest.raises(ValidationError):
        to_db_timestamp("2026-01-01")  # type: ignore[arg-type]


@pytest.mark.parametrize("bad", ["not a date", "", "2026-13-45T00:00:00+00:00"])
def test_invalid_text_raises_storage_error(bad):
    with pytest.raises(StorageError):
        from_db_timestamp(bad)


def test_text_without_timezone_raises_storage_error():
    with pytest.raises(StorageError):
        from_db_timestamp("2026-01-01T00:00:00")
