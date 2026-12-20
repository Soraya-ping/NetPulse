"""Turning a hostname into an IPv4 address using the operating system's resolver."""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable
from typing import Any

from netpulse.checks.target import ensure_pingable_ipv4
from netpulse.core.errors import DnsResolutionError, ValidationError

# Signature of socket.getaddrinfo; tests replace it with a fake so no real DNS is used.
AddressLookup = Callable[..., list[Any]]


def resolve_hostname(hostname: str, *, lookup: AddressLookup = socket.getaddrinfo) -> str:
    """Resolve ``hostname`` to one IPv4 address string.

    Raises :class:`DnsResolutionError` if the name cannot be resolved, has no
    IPv4 address, or resolves to an address that cannot be pinged (for example
    ``0.0.0.0``, which some DNS filters return for blocked names and which
    would otherwise make ping test the local computer instead).

    Note: Python's resolver has no timeout setting, so a slow DNS server can
    make this call wait for as long as the operating system allows.
    """
    try:
        entries = lookup(hostname, None, family=socket.AF_INET, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as exc:
        raise DnsResolutionError(f"DNS lookup for {hostname!r} failed: {exc}") from exc

    for entry in entries:
        try:
            candidate = entry[4][0]
        except (IndexError, TypeError):
            continue
        try:
            address = ipaddress.IPv4Address(candidate)
        except ValueError:
            continue
        try:
            ensure_pingable_ipv4(address, text=str(address))
        except ValidationError as exc:
            raise DnsResolutionError(
                f"{hostname!r} resolved to an address that cannot be pinged: {exc}"
            ) from exc
        return str(address)

    raise DnsResolutionError(f"DNS lookup for {hostname!r} returned no IPv4 address")
