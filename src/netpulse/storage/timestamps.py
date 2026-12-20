"""Conversion between timezone-aware datetimes and their SQLite text form.

Timestamps are stored as fixed-width ISO-8601 UTC text
(``2026-12-18T12:00:00.000000+00:00``), so string comparison and ``ORDER BY``
match chronological order.
"""

from __future__ import annotations

from datetime import UTC, datetime

from netpulse.core.errors import StorageError, ValidationError


def to_db_timestamp(value: datetime) -> str:
    """Encode an aware datetime as UTC text. Naive datetimes are rejected."""
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValidationError("timestamp must be a timezone-aware datetime")
    return value.astimezone(UTC).isoformat(timespec="microseconds")


def from_db_timestamp(text: str) -> datetime:
    """Decode text written by :func:`to_db_timestamp` into an aware UTC datetime."""
    try:
        parsed = datetime.fromisoformat(text)
    except (TypeError, ValueError) as exc:
        raise StorageError(f"Invalid timestamp stored in database: {text!r}") from exc
    if parsed.tzinfo is None:
        raise StorageError(f"Stored timestamp has no timezone: {text!r}")
    return parsed.astimezone(UTC)
