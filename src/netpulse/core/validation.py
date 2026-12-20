"""Reusable argument validation shared by models and repositories."""

from __future__ import annotations

from netpulse.core.errors import ValidationError


def validate_id(value: object, field: str = "id") -> int:
    """Return ``value`` if it is a positive integer, else raise :class:`ValidationError`.

    Booleans (a subclass of ``int`` in Python), strings, floats, ``None``, zero
    and negative numbers are all rejected.
    """
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(f"{field} must be a positive integer, got {value!r}")
    if value < 1:
        raise ValidationError(f"{field} must be a positive integer, got {value}")
    return value
