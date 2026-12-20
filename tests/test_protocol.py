"""Independent wire-format, UTF-8 and TCP-fragmentation checks."""

import socket
import struct
import threading
import unittest
from unittest.mock import patch

# Import the actual submission modules, not duplicate test copies.
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "submission"))

import protocol
import terminal


class ProtocolTest(unittest.TestCase):
    def test_offer_exact_wire_bytes(self):
        expected = struct.pack("!IBH32s", 0xABCDDCBA, 2, 54321, b"Depot")
        self.assertEqual(protocol.build_offer(54321, "Depot"), expected)
        self.assertEqual(protocol.parse_offer(expected), (54321, "Depot"))

    def test_invalid_offers(self):
        good = protocol.build_offer(1234, "Depot")
        for bad in (b"", good + b"x", good[:-1], b"\0" + good[1:],
                    good[:4] + b"\x03" + good[5:], good[:5] + b"\0\0" + good[7:]):
            with self.subTest(bad=bad), self.assertRaises(protocol.ProtocolError):
                protocol.parse_offer(bad)

    def test_petition_exact_wire_bytes(self):
        raw = "שלום".encode("utf-8")
        expected = struct.pack("!IB32sH", 0xABCDDCBA, 3, b"Ada", len(raw)) + raw
        self.assertEqual(protocol.build_petition("Ada", "שלום"), expected)

    def test_fragmented_tcp_and_coalesced_packets(self):
        packet = protocol.build_petition("Ada", "שלום")
        verdict = protocol.build_verdict(protocol.RESULT_GRANTED, "Bob", "OK")
        reader, writer = socket.socketpair()
        with reader, writer:
            reader.settimeout(2)
            def send():
                for byte in packet:
                    writer.sendall(bytes([byte]))
                writer.sendall(verdict)
            t = threading.Thread(target=send)
            t.start()
            self.assertEqual(protocol.read_petition(reader), ("Ada", "שלום"))
            self.assertEqual(protocol.read_verdict(reader), (1, "Bob", "OK"))
            t.join(2)

    def test_truncated_tcp_packet(self):
        reader, writer = socket.socketpair()
        with reader, writer:
            writer.sendall(protocol.build_petition("Ada", "hello")[:-1])
            writer.shutdown(socket.SHUT_WR)
            with self.assertRaises(protocol.ConnectionClosedError):
                protocol.read_petition(reader)

    def test_petition_boundaries(self):
        for text in ("", "a" * 1025, "é" * 513):
            with self.assertRaises(ValueError):
                protocol.build_petition("Ada", text)
        self.assertEqual(len(protocol.build_petition("Ada", "é" * 512)),
                         protocol.PETITION_HEADER_SIZE + 1024)

    def test_invalid_petition_length_or_encoding(self):
        for declared, data in ((0, b""), (1025, b""), (1, b"\xff")):
            reader, writer = socket.socketpair()
            with reader, writer:
                writer.sendall(struct.pack("!IB32sH", 0xABCDDCBA, 3, b"Ada", declared) + data)
                with self.assertRaises(protocol.ProtocolError):
                    protocol.read_petition(reader)

    def test_result_unavailable_and_invalid_result(self):
        packet = protocol.build_verdict(0xF, "Bob", "Unavailable")
        expected = struct.pack("!IBB32sH", 0xABCDDCBA, 4, 0xF, b"Bob", 11) + b"Unavailable"
        self.assertEqual(packet, expected)
        with self.assertRaises(protocol.ProtocolError):
            protocol.build_verdict(2, "Bob", "Invalid")

    def test_long_utf8_rationale_truncation(self):
        packet = protocol.build_verdict(1, "Bob", "🙂" * 20000)
        text = packet[protocol.VERDICT_HEADER_SIZE:]
        self.assertLessEqual(len(text), 65535)
        self.assertEqual(text.decode("utf-8"), "🙂" * (65535 // 4))

    def test_name_padding_and_truncation(self):
        self.assertEqual(len(protocol.encode_name("é" * 40)), 32)
        self.assertEqual(protocol.decode_name(protocol.encode_name("é" * 40)), "é" * 16)
        self.assertEqual(protocol.encode_name("Ada"), b"Ada" + b"\0" * 29)


    def test_wrong_cookie_in_each_tcp_message(self):
        # Build packets independently of our serializer, as another team would.
        wrong = 0xDEADBEEF
        for packet, read in (
            (struct.pack("!IB32sH", wrong, 3, b"Ada", 2) + b"OK", protocol.read_petition),
            (struct.pack("!IBB32sH", wrong, 4, 1, b"Bob", 2) + b"OK", protocol.read_verdict),
        ):
            with self.subTest(packet=packet):
                reader, writer = socket.socketpair()
                with reader, writer:
                    writer.sendall(packet)
                    with self.assertRaisesRegex(protocol.ProtocolError, "cookie"):
                        read(reader)

    def test_independent_valid_petition_and_verdict(self):
        # Valid bytes constructed with the assignment's literal field layout.
        reader, writer = socket.socketpair()
        with reader, writer:
            writer.sendall(struct.pack("!IB32sH", 0xABCDDCBA, 3, b"External", 5) + b"hello")
            self.assertEqual(protocol.read_petition(reader), ("External", "hello"))
            writer.sendall(struct.pack("!IBB32sH", 0xABCDDCBA, 4, 1, b"Rival", 2) + b"OK")
            self.assertEqual(protocol.read_verdict(reader), (1, "Rival", "OK"))


class TerminalDiscoveryTest(unittest.TestCase):
    def test_ignores_invalid_and_unpreferred_offers(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp, \
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            udp.bind(("127.0.0.1", 0))
            for data in (b"junk", protocol.build_offer(1111, "Chosen") + b"extra",
                         protocol.build_offer(4321, "Other"),
                         protocol.build_offer(9876, "Chosen")):
                sender.sendto(data, udp.getsockname())
            self.assertEqual(terminal.find_depot(udp, "chosen"),
                             ("127.0.0.1", 9876, "Chosen"))

    def test_discovery_timeout(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            udp.bind(("127.0.0.1", 0))
            with patch.object(terminal, "DISCOVERY_TIMEOUT", 0.05):
                with self.assertRaises(TimeoutError):
                    terminal.find_depot(udp)

    def test_reuse_port(self):
        if not hasattr(socket, "SO_REUSEPORT"):
            self.skipTest("SO_REUSEPORT absent on this platform")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        with patch.object(protocol, "OFFER_UDP_PORT", port):
            with terminal.open_offer_socket() as first, terminal.open_offer_socket() as second, \
                    socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
                # Prove both listeners can receive the same loopback broadcast,
                # not merely bind without an Address already in use error.
                sender.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                packet = struct.pack("!IBH32s", 0xABCDDCBA, 2, 1234, b"Peer")
                sender.sendto(packet, ("127.255.255.255", port))
                for listener in (first, second):
                    listener.settimeout(2)
                    self.assertEqual(listener.recvfrom(65535)[0], packet)


    def test_independent_wire_server_against_terminal(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            listener.settimeout(3)
            seen = []
            def peer():
                conn, _ = listener.accept()
                with conn, conn.makefile("rb") as stream:
                    conn.settimeout(3)
                    cookie, kind, name, length = struct.unpack("!IB32sH", stream.read(39))
                    seen.append((cookie, kind, name.rstrip(b"\x00"), stream.read(length)))
                    conn.sendall(struct.pack("!IBB32sH", 0xABCDDCBA, 4, 1, b"Peer", 2) + b"OK")
            thread = threading.Thread(target=peer, daemon=True)
            thread.start()
            self.assertEqual(terminal.request_verdict("127.0.0.1", listener.getsockname()[1],
                                                     "Ada", "hello"), (1, "Peer", "OK"))
            thread.join(3)
            self.assertFalse(thread.is_alive())
            self.assertEqual(seen, [(0xABCDDCBA, 3, b"Ada", b"hello")])
