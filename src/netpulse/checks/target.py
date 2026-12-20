"""Checking that a user-supplied target is a sensible IPv4 address or hostname.

Invalid input raises :class:`~netpulse.core.errors.ValidationError`. That is
deliberately different from a *failed check*: bad input means no check was ever
attempted.

These rules also protect the ``ping`` command line. A target such as ``-n``
would be read by ping as an option, so anything starting with ``-`` is
rejected here, long before a command is built.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from enum import StrEnum

from netpulse.core.errors import ValidationError

MAX_HOSTNAME_LENGTH = 253
MAX_LABEL_LENGTH = 63

_LABEL_PATTERN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")
_BROADCAST = ipaddress.IPv4Address("255.255.255.255")


class TargetKind(StrEnum):
    """What kind of target the user typed."""

    IPV4 = "ipv4"
    HOSTNAME = "hostname"


@dataclass(frozen=True, slots=True)
class ValidatedTarget:
    """A target that passed validation.

    ``original`` is the text as the user gave it (surrounding spaces removed,
    capitalisation kept). ``ipv4`` is set only when the target is an IPv4 address.
    """

    original: str
    kind: TargetKind
    ipv4: str | None = None


def ensure_pingable_ipv4(address: ipaddress.IPv4Address, *, text: str) -> None:
    """Reject IPv4 addresses that make no sense as a ping destination."""
    if address.is_unspecified:
        raise ValidationError(f"{text!r} is the 'unspecified' address and cannot be pinged")
    if address == _BROADCAST:
        raise ValidationError(f"{text!r} is the broadcast address and cannot be pinged")
    if address.is_multicast:
        raise ValidationError(f"{text!r} is a multicast address and cannot be pinged")


def validate_ipv4(text: str) -> str:
    """Return ``text`` as a normalised IPv4 address string, or raise ValidationError."""
    if not isinstance(text, str):
        raise ValidationError(f"IPv4 address must be a string, got {type(text).__name__}")
    try:
        address = ipaddress.IPv4Address(text)
    except ValueError as exc:
        raise ValidationError(f"{text!r} is not a valid IPv4 address ({exc})") from None
    ensure_pingable_ipv4(address, text=text)
    return str(address)


def validate_hostname(text: str) -> str:
    """Return ``text`` if it is a valid hostname, or raise ValidationError.

    Rules: letters, digits and hyphens only; labels (the parts between dots) are
    1-63 characters and cannot start or end with a hyphen; total length at most
    253; the last label cannot be all digits. One trailing dot is allowed.
    """
    if not isinstance(text, str):
        raise ValidationError(f"hostname must be a string, got {type(text).__name__}")
    body = text[:-1] if text.endswith(".") else text
    if not body:
        raise ValidationError("hostname must not be empty")
    if len(body) > MAX_HOSTNAME_LENGTH:
        raise ValidationError(f"hostname is too long ({len(body)} > {MAX_HOSTNAME_LENGTH})")
    if not body.isascii():
        raise ValidationError(
            f"hostname {text!r} contains non-ASCII characters; write international names "
            "in their 'xn--' form"
        )
    labels = body.split(".")
    for label in labels:
        if not label:
            raise ValidationError(f"hostname {text!r} has an empty part (check the dots)")
        if len(label) > MAX_LABEL_LENGTH:
            raise ValidationError(
                f"hostname part {label[:20]!r}... is too long ({len(label)} > {MAX_LABEL_LENGTH})"
            )
        if label.startswith("-") or label.endswith("-"):
            raise ValidationError(f"hostname part {label!r} must not start or end with '-'")
        if not _LABEL_PATTERN.fullmatch(label):
            bad = next(c for c in label if not (c.isalnum() or c == "-"))
            raise ValidationError(f"hostname {text!r} contains an invalid character: {bad!r}")
    if labels[-1].isdigit():
        raise ValidationError(f"hostname {text!r} must not end with an all-number part")
    return text


def validate_target(value: str) -> ValidatedTarget:
    """Decide whether ``value`` is an IPv4 address or a hostname, and validate it.

    Raises ValidationError with a specific message if it is neither.
    """
    if not isinstance(value, str):
        raise ValidationError(f"target must be a string, got {type(value).__name__}")
    text = value.strip()
    if not text:
        raise ValidationError("target must not be empty")
    if len(text) > MAX_HOSTNAME_LENGTH + 1:
        raise ValidationError(f"target is too long ({len(text)} characters)")
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise ValidationError("target must not contain spaces or control characters")
    if text.startswith("-"):
        raise ValidationError("target must not start with '-'")
    if ":" in text:
        raise ValidationError(
            "IPv6 addresses and 'host:port' targets are not supported; "
            "enter an IPv4 address or a hostname"
        )

    body = text[:-1] if text.endswith(".") else text
    if body and all(label.isdigit() for label in body.split(".")):
        # Looks like numbers only, so it must be a proper IPv4 address, never a hostname.
        if text.endswith("."):
            raise ValidationError(f"IPv4 address {text!r} must not end with a dot")
        return ValidatedTarget(original=text, kind=TargetKind.IPV4, ipv4=validate_ipv4(text))

    validate_hostname(text)
    return ValidatedTarget(original=text, kind=TargetKind.HOSTNAME)
