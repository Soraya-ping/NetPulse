"""Tests for netpulse.checks.dns_resolution. No real DNS is ever used."""

import socket

import pytest

from netpulse.checks.dns_resolution import resolve_hostname
from netpulse.core.errors import CheckError, DnsResolutionError, ValidationError


def _entry(ip: str):
    """Shape of one socket.getaddrinfo() result."""
    return (socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0))


class FakeLookup:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        if self.error is not None:
            raise self.error
        return self.result


class TestSuccess:
    def test_returns_resolved_ipv4_address(self):
        lookup = FakeLookup([_entry("93.184.216.34")])
        assert resolve_hostname("example.com", lookup=lookup) == "93.184.216.34"

    def test_asks_for_ipv4_only(self):
        lookup = FakeLookup([_entry("10.0.0.5")])
        resolve_hostname("router.local", lookup=lookup)
        args, kwargs = lookup.calls[0]
        assert args[0] == "router.local"
        assert kwargs["family"] == socket.AF_INET

    def test_uses_first_address_when_several_are_returned(self):
        lookup = FakeLookup([_entry("10.0.0.1"), _entry("10.0.0.2")])
        assert resolve_hostname("multi.example", lookup=lookup) == "10.0.0.1"

    def test_skips_unusable_entries_before_a_good_one(self):
        lookup = FakeLookup(
            [("bad",), (socket.AF_INET, 1, 6, "", ("not-an-ip", 0)), _entry("10.0.0.9")]
        )
        assert resolve_hostname("odd.example", lookup=lookup) == "10.0.0.9"


class TestFailure:
    def test_name_not_found_raises_dns_error(self):
        lookup = FakeLookup(error=socket.gaierror(11001, "getaddrinfo failed"))
        with pytest.raises(DnsResolutionError, match="getaddrinfo failed"):
            resolve_hostname("nope.invalid", lookup=lookup)

    def test_error_message_names_the_host(self):
        lookup = FakeLookup(error=socket.gaierror(-2, "Name or service not known"))
        with pytest.raises(DnsResolutionError, match="nope.invalid"):
            resolve_hostname("nope.invalid", lookup=lookup)

    def test_original_exception_is_kept_as_cause(self):
        original = socket.gaierror(-2, "Name or service not known")
        with pytest.raises(DnsResolutionError) as info:
            resolve_hostname("x.invalid", lookup=FakeLookup(error=original))
        assert info.value.__cause__ is original

    def test_other_os_errors_are_wrapped(self):
        with pytest.raises(DnsResolutionError):
            resolve_hostname("x.example", lookup=FakeLookup(error=OSError("network down")))

    def test_unicode_errors_are_wrapped(self):
        with pytest.raises(DnsResolutionError):
            resolve_hostname("x.example", lookup=FakeLookup(error=UnicodeError("label empty")))

    def test_empty_result_raises(self):
        with pytest.raises(DnsResolutionError, match="no IPv4"):
            resolve_hostname("empty.example", lookup=FakeLookup([]))

    def test_only_unusable_entries_raises(self):
        with pytest.raises(DnsResolutionError, match="no IPv4"):
            resolve_hostname("odd.example", lookup=FakeLookup([("bad",)]))

    @pytest.mark.parametrize("blocked", ["0.0.0.0", "224.0.0.1", "255.255.255.255"])
    def test_unpingable_resolved_address_is_rejected(self, blocked):
        # Some DNS filters answer 0.0.0.0 for blocked names; pinging that would test this PC.
        with pytest.raises(DnsResolutionError, match="cannot be pinged"):
            resolve_hostname("blocked.example", lookup=FakeLookup([_entry(blocked)]))


class TestErrorType:
    def test_dns_error_is_a_check_error_not_a_validation_error(self):
        assert issubclass(DnsResolutionError, CheckError)
        assert not issubclass(DnsResolutionError, ValidationError)
        assert not issubclass(DnsResolutionError, ValueError)
