"""Tests for netpulse.checks.target: IPv4 and hostname validation."""

import pytest

from netpulse.checks.target import (
    TargetKind,
    validate_hostname,
    validate_ipv4,
    validate_target,
)
from netpulse.core.errors import ValidationError


class TestValidIPv4:
    @pytest.mark.parametrize(
        "text",
        ["192.168.1.1", "8.8.8.8", "127.0.0.1", "10.0.0.254", "255.255.255.254", "1.1.1.1"],
    )
    def test_accepts_valid_addresses(self, text):
        target = validate_target(text)
        assert target.kind is TargetKind.IPV4
        assert target.ipv4 == text
        assert target.original == text

    def test_surrounding_whitespace_is_removed(self):
        target = validate_target("  192.168.1.1  \n")
        assert target.original == "192.168.1.1"
        assert target.ipv4 == "192.168.1.1"

    def test_validate_ipv4_returns_normalised_string(self):
        assert validate_ipv4("10.1.2.3") == "10.1.2.3"


class TestInvalidIPv4:
    @pytest.mark.parametrize(
        "text",
        [
            "999.1.1.1",
            "256.0.0.1",
            "1.2.3",
            "1.2.3.4.5",
            "192.168.01.1",  # leading zero is ambiguous (octal?) so it is rejected
            "1234",
            "1.2.3.4.",
            "300.300.300.300",
        ],
    )
    def test_rejects_malformed_numeric_targets(self, text):
        with pytest.raises(ValidationError):
            validate_target(text)

    def test_number_like_text_is_never_treated_as_hostname(self):
        with pytest.raises(ValidationError, match="IPv4"):
            validate_target("999.1.1.1")

    @pytest.mark.parametrize(
        ("text", "word"),
        [
            ("0.0.0.0", "unspecified"),
            ("255.255.255.255", "broadcast"),
            ("224.0.0.1", "multicast"),
            ("239.255.255.250", "multicast"),
        ],
    )
    def test_rejects_addresses_that_cannot_be_pinged(self, text, word):
        with pytest.raises(ValidationError, match=word):
            validate_target(text)

    @pytest.mark.parametrize("text", ["::1", "2001:db8::1", "fe80::1%eth0", "example.com:80"])
    def test_rejects_ipv6_and_host_with_port(self, text):
        with pytest.raises(ValidationError, match="IPv6"):
            validate_target(text)

    def test_validate_ipv4_rejects_non_string(self):
        with pytest.raises(ValidationError):
            validate_ipv4(None)  # type: ignore[arg-type]


class TestValidHostnames:
    @pytest.mark.parametrize(
        "text",
        [
            "localhost",
            "router",
            "example.com",
            "my-host.local",
            "a.b.c.d.example.org",
            "EXAMPLE.COM",
            "host1",
            "xn--bcher-kva.example",
            "example.com.",
        ],
    )
    def test_accepts_valid_hostnames(self, text):
        target = validate_target(text)
        assert target.kind is TargetKind.HOSTNAME
        assert target.ipv4 is None
        assert target.original == text

    def test_capitalisation_is_preserved(self):
        assert validate_target("Example.COM").original == "Example.COM"

    def test_label_of_63_characters_is_allowed(self):
        assert validate_hostname("a" * 63 + ".com") == "a" * 63 + ".com"

    def test_total_length_of_253_is_allowed(self):
        name = ".".join(["a" * 63, "a" * 63, "a" * 63, "a" * 61])
        assert len(name) == 253
        assert validate_hostname(name) == name


class TestInvalidHostnames:
    @pytest.mark.parametrize(
        "text",
        [
            "-bad.com",
            "bad-.com",
            "bad..com",
            ".bad.com",
            "under_score.com",
            "bad!.com",
            "example.123",
            "http://example.com",
            "example.com/path",
            "münchen.de",
        ],
    )
    def test_rejects_invalid_hostnames(self, text):
        with pytest.raises(ValidationError):
            validate_target(text)

    @pytest.mark.parametrize("text", ["exa mple.com", "exa\tmple.com", "host\nname", "a\x00b.com"])
    def test_rejects_spaces_and_control_characters(self, text):
        with pytest.raises(ValidationError, match="spaces or control"):
            validate_target(text)

    def test_rejects_label_longer_than_63(self):
        with pytest.raises(ValidationError, match="too long"):
            validate_target("a" * 64 + ".com")

    def test_rejects_name_longer_than_253(self):
        name = ".".join(["a" * 63] * 4)
        with pytest.raises(ValidationError, match="too long"):
            validate_target(name)

    @pytest.mark.parametrize("text", ["-n", "--help", "-w", "-c"])
    def test_rejects_ping_option_lookalikes(self, text):
        with pytest.raises(ValidationError, match="'-'"):
            validate_target(text)

    @pytest.mark.parametrize("text", ["", "   ", "\t\n", "."])
    def test_rejects_empty_targets(self, text):
        with pytest.raises(ValidationError):
            validate_target(text)

    @pytest.mark.parametrize("value", [None, 123, b"example.com", ["example.com"]])
    def test_rejects_non_strings(self, value):
        with pytest.raises(ValidationError, match="string"):
            validate_target(value)  # type: ignore[arg-type]

    def test_error_messages_name_the_problem(self):
        with pytest.raises(ValidationError, match="invalid character"):
            validate_target("bad!.com")
        with pytest.raises(ValidationError, match="empty part"):
            validate_target("bad..com")

    def test_validation_error_is_a_value_error(self):
        with pytest.raises(ValueError):
            validate_target("999.1.1.1")


class TestValidateHostnameDirectly:
    def test_rejects_non_string(self):
        with pytest.raises(ValidationError):
            validate_hostname(5)  # type: ignore[arg-type]

    def test_rejects_empty(self):
        with pytest.raises(ValidationError):
            validate_hostname("")
