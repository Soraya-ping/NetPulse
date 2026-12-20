"""Tests for reading ping output.

The two WINDOWS_*_REAL samples were captured by the project owner on Windows 11
(``ping -n 4 127.0.0.1`` and ``ping -n 2 -w 1000 192.0.2.1``). All other samples
were written by hand from the known formats of Windows and Linux (iputils)
ping; they are representative, not captured from a specific machine.
"""

import pytest

from netpulse.checks.ping import PingReport, parse_ping_output
from netpulse.core.errors import PingExecutionError

# ---- Real Windows 11 captures -------------------------------------------------------------

WINDOWS_SUCCESS_REAL = """\
Pinging 127.0.0.1 with 32 bytes of data:
Reply from 127.0.0.1: bytes=32 time<1ms TTL=128
Reply from 127.0.0.1: bytes=32 time<1ms TTL=128
Reply from 127.0.0.1: bytes=32 time<1ms TTL=128
Reply from 127.0.0.1: bytes=32 time<1ms TTL=128
Ping statistics for 127.0.0.1:
Packets: Sent = 4, Received = 4, Lost = 0 (0% loss),
Minimum = 0ms, Maximum = 0ms, Average = 0ms
"""

WINDOWS_TIMEOUT_REAL = """\
Pinging 192.0.2.1 with 32 bytes of data:
Request timed out.
Request timed out.
Ping statistics for 192.0.2.1:
Packets: Sent = 2, Received = 0, Lost = 2 (100% loss).
"""

# ---- Hand-written samples -----------------------------------------------------------------

WINDOWS_EXACT_TIMES = """\
Pinging 10.0.0.5 with 32 bytes of data:
Reply from 10.0.0.5: bytes=32 time=2ms TTL=64
Reply from 10.0.0.5: bytes=32 time=4ms TTL=64

Ping statistics for 10.0.0.5:
    Packets: Sent = 2, Received = 2, Lost = 0 (0% loss),
Approximate round trip times in milli-seconds:
    Minimum = 2ms, Maximum = 4ms, Average = 3ms
"""

WINDOWS_PARTIAL_LOSS = """\
Pinging 10.0.0.5 with 32 bytes of data:
Reply from 10.0.0.5: bytes=32 time=2ms TTL=64
Request timed out.
Reply from 10.0.0.5: bytes=32 time<1ms TTL=64
Request timed out.

Ping statistics for 10.0.0.5:
    Packets: Sent = 4, Received = 2, Lost = 2 (50% loss),
Approximate round trip times in milli-seconds:
    Minimum = 0ms, Maximum = 2ms, Average = 1ms
"""

# A router answers "unreachable": Windows still counts it as "Received" in the summary.
WINDOWS_UNREACHABLE_FROM_ROUTER = """\
Pinging 10.9.9.9 with 32 bytes of data:
Reply from 192.168.1.1: Destination host unreachable.
Reply from 192.168.1.1: Destination host unreachable.

Ping statistics for 10.9.9.9:
    Packets: Sent = 2, Received = 2, Lost = 0 (0% loss),
"""

WINDOWS_TTL_EXPIRED = """\
Pinging 10.9.9.9 with 32 bytes of data:
Reply from 192.168.1.1: TTL expired in transit.

Ping statistics for 10.9.9.9:
    Packets: Sent = 1, Received = 1, Lost = 0 (0% loss),
"""

WINDOWS_GENERAL_FAILURE = """\
Pinging 192.0.2.1 with 32 bytes of data:
PING: transmit failed. General failure.
PING: transmit failed. General failure.
"""

WINDOWS_GERMAN = """\
Ping wird ausgef\u00fchrt f\u00fcr 192.168.1.1 mit 32 Bytes Daten:
Antwort von 192.168.1.1: Bytes=32 Zeit=3ms TTL=64
Antwort von 192.168.1.1: Bytes=32 Zeit=5ms TTL=64

Ping-Statistik f\u00fcr 192.168.1.1:
    Pakete: Gesendet = 2, Empfangen = 2, Verloren = 0 (0% Verlust),
"""

WINDOWS_SPANISH_SUBMS = """\
Haciendo ping a 192.168.1.1 con 32 bytes de datos:
Respuesta desde 192.168.1.1: bytes=32 tiempo<1m TTL=64
Respuesta desde 192.168.1.1: bytes=32 tiempo=3ms TTL=64

Estad\u00edsticas de ping para 192.168.1.1:
    Paquetes: enviados = 2, recibidos = 2, perdidos = 0
    (0% perdidos),
"""

LINUX_SUCCESS = """\
PING 8.8.8.8 (8.8.8.8) 56(84) bytes of data.
64 bytes from 8.8.8.8: icmp_seq=1 ttl=117 time=11.2 ms
64 bytes from 8.8.8.8: icmp_seq=2 ttl=117 time=10.8 ms
64 bytes from 8.8.8.8: icmp_seq=3 ttl=117 time=11.0 ms
64 bytes from 8.8.8.8: icmp_seq=4 ttl=117 time=11.0 ms

--- 8.8.8.8 ping statistics ---
4 packets transmitted, 4 received, 0% packet loss, time 3005ms
rtt min/avg/max/mdev = 10.800/11.000/11.200/0.141 ms
"""

LINUX_PARTIAL_LOSS = """\
PING 10.0.0.5 (10.0.0.5) 56(84) bytes of data.
64 bytes from 10.0.0.5: icmp_seq=1 ttl=64 time=0.500 ms
64 bytes from 10.0.0.5: icmp_seq=3 ttl=64 time=1.500 ms

--- 10.0.0.5 ping statistics ---
4 packets transmitted, 2 received, 50% packet loss, time 3070ms
rtt min/avg/max/mdev = 0.500/1.000/1.500/0.500 ms
"""

LINUX_TOTAL_LOSS = """\
PING 192.0.2.1 (192.0.2.1) 56(84) bytes of data.

--- 192.0.2.1 ping statistics ---
2 packets transmitted, 0 received, 100% packet loss, time 1001ms
"""

LINUX_UNREACHABLE_FROM_ROUTER = """\
PING 10.9.9.9 (10.9.9.9) 56(84) bytes of data.
From 192.168.1.1 icmp_seq=1 Destination Host Unreachable
From 192.168.1.1 icmp_seq=2 Destination Host Unreachable

--- 10.9.9.9 ping statistics ---
2 packets transmitted, 0 received, +2 errors, 100% packet loss, time 1001ms
"""

LINUX_NETWORK_UNREACHABLE = "ping: connect: Network is unreachable\n"

LINUX_DUPLICATE = """\
PING 10.0.0.5 (10.0.0.5) 56(84) bytes of data.
64 bytes from 10.0.0.5: icmp_seq=1 ttl=64 time=1.000 ms
64 bytes from 10.0.0.5: icmp_seq=1 ttl=64 time=1.200 ms (DUP!)

--- 10.0.0.5 ping statistics ---
1 packets transmitted, 1 received, +1 duplicates, 0% packet loss, time 0ms
"""


class TestRealWindowsSamples:
    def test_successful_ping_is_parsed(self):
        report = parse_ping_output(WINDOWS_SUCCESS_REAL, attempts=4)
        assert report.replies_received == 4
        assert report.packet_loss_percent == 0.0

    def test_sub_millisecond_latency_is_not_turned_into_a_number(self):
        report = parse_ping_output(WINDOWS_SUCCESS_REAL, attempts=4)
        assert report.latency_ms is None
        assert report.latency_below_ms == 1.0

    def test_summary_minimum_zero_is_not_used_as_latency(self):
        report = parse_ping_output(WINDOWS_SUCCESS_REAL, attempts=4)
        assert report.latency_ms != 0.0
        assert report.latency_below_ms != 0.0

    def test_crlf_line_endings_are_handled(self):
        report = parse_ping_output(WINDOWS_SUCCESS_REAL.replace("\n", "\r\n"), attempts=4)
        assert report.replies_received == 4

    def test_timeout_ping_has_no_replies_and_full_loss(self):
        report = parse_ping_output(WINDOWS_TIMEOUT_REAL, attempts=2)
        assert report.replies_received == 0
        assert report.packet_loss_percent == 100.0
        assert report.latency_ms is None
        assert report.latency_below_ms is None


class TestWindowsVariants:
    def test_exact_times_give_exact_average(self):
        report = parse_ping_output(WINDOWS_EXACT_TIMES, attempts=2)
        assert report.latency_ms == 3.0
        assert report.latency_below_ms is None

    def test_partial_loss_is_counted_from_replies(self):
        report = parse_ping_output(WINDOWS_PARTIAL_LOSS, attempts=4)
        assert report.replies_received == 2
        assert report.packet_loss_percent == 50.0

    def test_mixed_exact_and_sub_ms_gives_only_an_upper_bound(self):
        # replies: 2 ms and "<1 ms" -> the average is strictly below (2 + 1) / 2 = 1.5.
        report = parse_ping_output(WINDOWS_PARTIAL_LOSS, attempts=4)
        assert report.latency_ms is None
        assert report.latency_below_ms == 1.5

    def test_router_unreachable_reply_is_not_counted_as_a_reply(self):
        report = parse_ping_output(WINDOWS_UNREACHABLE_FROM_ROUTER, attempts=2)
        assert report.replies_received == 0
        assert report.packet_loss_percent == 100.0

    def test_ttl_expired_is_not_counted_as_a_reply(self):
        report = parse_ping_output(WINDOWS_TTL_EXPIRED, attempts=1)
        assert report.replies_received == 0

    def test_general_failure_is_an_error_not_an_offline_device(self):
        with pytest.raises(PingExecutionError, match="General failure"):
            parse_ping_output(WINDOWS_GENERAL_FAILURE, attempts=2)

    def test_german_output_is_parsed(self):
        report = parse_ping_output(WINDOWS_GERMAN, attempts=2)
        assert report.replies_received == 2
        assert report.latency_ms == 4.0

    def test_spanish_sub_millisecond_marker_is_understood(self):
        report = parse_ping_output(WINDOWS_SPANISH_SUBMS, attempts=2)
        assert report.replies_received == 2
        assert report.latency_ms is None
        assert report.latency_below_ms == 2.0  # mean of 1 (from "<1m") and 3


class TestLinuxSamples:
    def test_success(self):
        report = parse_ping_output(LINUX_SUCCESS, attempts=4)
        assert report.replies_received == 4
        assert report.packet_loss_percent == 0.0
        assert report.latency_ms == 11.0
        assert report.latency_below_ms is None

    def test_partial_loss(self):
        report = parse_ping_output(LINUX_PARTIAL_LOSS, attempts=4)
        assert report.replies_received == 2
        assert report.packet_loss_percent == 50.0
        assert report.latency_ms == 1.0

    def test_total_loss(self):
        report = parse_ping_output(LINUX_TOTAL_LOSS, attempts=2)
        assert report.replies_received == 0
        assert report.packet_loss_percent == 100.0

    def test_unreachable_from_router_is_no_reply(self):
        report = parse_ping_output(LINUX_UNREACHABLE_FROM_ROUTER, attempts=2)
        assert report.replies_received == 0

    def test_network_unreachable_is_an_error(self):
        with pytest.raises(PingExecutionError, match="Network is unreachable"):
            parse_ping_output(LINUX_NETWORK_UNREACHABLE, attempts=2)

    def test_duplicate_replies_are_ignored(self):
        report = parse_ping_output(LINUX_DUPLICATE, attempts=1)
        assert report.replies_received == 1
        assert report.latency_ms == 1.0


class TestUnusableOutput:
    @pytest.mark.parametrize("output", ["", "\n\n", "   "])
    def test_empty_output_is_an_error(self, output):
        with pytest.raises(PingExecutionError, match="no output"):
            parse_ping_output(output, attempts=4)

    def test_garbage_output_is_an_error(self):
        with pytest.raises(PingExecutionError, match="did not complete normally"):
            parse_ping_output("something unexpected happened", attempts=4)

    def test_more_replies_than_attempts_is_an_error(self):
        with pytest.raises(PingExecutionError, match="replies"):
            parse_ping_output(LINUX_SUCCESS, attempts=2)

    def test_long_output_is_shortened_in_the_error_message(self):
        with pytest.raises(PingExecutionError) as info:
            parse_ping_output("x" * 5000, attempts=1)
        assert len(str(info.value)) < 400

    def test_reply_without_a_time_gives_no_latency(self):
        output = "Reply from 1.1.1.1: bytes=32 TTL=64\n"
        report = parse_ping_output(output, attempts=1)
        assert report.replies_received == 1
        assert report.latency_ms is None
        assert report.latency_below_ms is None

    def test_decimal_comma_is_understood(self):
        output = "64 bytes from 1.1.1.1: icmp_seq=1 ttl=64 time=0,5 ms\n"
        assert parse_ping_output(output, attempts=1).latency_ms == 0.5


class TestPingReport:
    @pytest.mark.parametrize(
        ("attempts", "replies", "expected"),
        [(4, 4, 0.0), (4, 3, 25.0), (4, 0, 100.0), (3, 2, 33.33), (10, 9, 10.0)],
    )
    def test_packet_loss_is_calculated_from_replies(self, attempts, replies, expected):
        assert PingReport(attempts, replies).packet_loss_percent == expected
