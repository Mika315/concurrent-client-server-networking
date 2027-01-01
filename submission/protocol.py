"""
protocol.py - Shared packet formats and helpers for the Terminal and the Depot.

All network-format details live here, so the Terminal and the Depot always
agree on the wire format. Every packet starts with the magic cookie 0xabcddcba.
All numbers are in network byte order (big-endian, the "!" in struct formats).
All text is UTF-8.
"""

import struct

# ----------------------------------------------------------------------------
# Constants (defined once, here, and imported everywhere else)
# ----------------------------------------------------------------------------
MAGIC_COOKIE = 0xABCDDCBA

MSG_TYPE_OFFER = 0x2
MSG_TYPE_PETITION = 0x3
MSG_TYPE_VERDICT = 0x4

RESULT_DENIED = 0x0
RESULT_GRANTED = 0x1
RESULT_UNAVAILABLE = 0xF

OFFER_UDP_PORT = 13137          # Terminals always listen for offers here
NAME_FIELD_SIZE = 32            # Depot name / citizen name / rival name field
MAX_PETITION_BYTES = 1024       # Petition text must be 1..1024 bytes

# struct formats. "!" = network byte order, I = 4 bytes, B = 1 byte, H = 2 bytes,
# 32s = 32-byte raw string.
OFFER_FORMAT = "!IBH32s"                 # cookie, type, tcp port, depot name
PETITION_HEADER_FORMAT = "!IB32sH"       # cookie, type, citizen name, text length
VERDICT_HEADER_FORMAT = "!IBB32sH"       # cookie, type, result, rival name, text length

OFFER_SIZE = struct.calcsize(OFFER_FORMAT)                       # 39 bytes
PETITION_HEADER_SIZE = struct.calcsize(PETITION_HEADER_FORMAT)   # 39 bytes
VERDICT_HEADER_SIZE = struct.calcsize(VERDICT_HEADER_FORMAT)     # 40 bytes


class ProtocolError(Exception):
    """Raised when a packet is malformed (bad cookie, bad type, bad length...)."""


class ConnectionClosedError(Exception):
    """Raised when the other side closes the TCP connection in the middle of a packet."""


# ----------------------------------------------------------------------------
# Name field helpers
# ----------------------------------------------------------------------------
def encode_name(name):
    """Encode a name into exactly 32 bytes: UTF-8, truncated or padded with 0x00.

    Truncating raw bytes can cut a multi-byte UTF-8 character in half, so we
    drop any broken trailing character before padding.
    """
    raw = name.encode("utf-8")[:NAME_FIELD_SIZE]
    raw = raw.decode("utf-8", errors="ignore").encode("utf-8")
    return raw.ljust(NAME_FIELD_SIZE, b"\x00")


def decode_name(raw):
    """Decode a 32-byte name field: strip the 0x00 padding, decode UTF-8 leniently
    (another team's code might send a cut character)."""
    return raw.rstrip(b"\x00").decode("utf-8", errors="replace")


# ----------------------------------------------------------------------------
# TCP helpers: validate text and read exactly n bytes
# ----------------------------------------------------------------------------
def decode_text(raw):
    """Reject malformed UTF-8 in a variable-length text field."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as err:
        raise ProtocolError("invalid UTF-8 text") from err


def recv_exact(sock, num_bytes):
    """Read exactly num_bytes from a TCP socket.

    TCP is a byte stream, not a sequence of messages: one recv() may return only
    part of what we need, so we loop until we have everything.
    Raises ConnectionClosedError if the peer closes the connection early.
    socket.timeout propagates to the caller if the socket has a timeout set.
    """
    chunks = []
    remaining = num_bytes
    while remaining > 0:
        chunk = sock.recv(remaining)
        if not chunk:  # empty bytes means the peer closed the connection
            raise ConnectionClosedError(
                f"connection closed after {num_bytes - remaining} of {num_bytes} bytes")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


# ----------------------------------------------------------------------------
# Offer (UDP, Depot -> Terminal)
# ----------------------------------------------------------------------------
def build_offer(tcp_port, depot_name):
    """Build an offer packet announcing the Depot's TCP port and name."""
    if not 1 <= tcp_port <= 65535:
        raise ProtocolError("TCP port must be 1..65535")
    return struct.pack(OFFER_FORMAT, MAGIC_COOKIE, MSG_TYPE_OFFER, tcp_port,
                       encode_name(depot_name))


def parse_offer(data):
    """Parse an offer datagram. Returns (tcp_port, depot_name).

    Raises ProtocolError for anything that is not a valid offer, so a Terminal
    can simply ignore garbage from other teams on the shared network.
    """
    if len(data) != OFFER_SIZE:
        raise ProtocolError(f"wrong offer size ({len(data)} bytes)")
    cookie, msg_type, tcp_port, raw_name = struct.unpack(OFFER_FORMAT, data)
    if cookie != MAGIC_COOKIE:
        raise ProtocolError(f"bad magic cookie 0x{cookie:08x}")
    if msg_type != MSG_TYPE_OFFER:
        raise ProtocolError(f"not an offer (type 0x{msg_type:x})")
    if tcp_port == 0:
        raise ProtocolError("offer with TCP port 0")
    return tcp_port, decode_name(raw_name)


# ----------------------------------------------------------------------------
# Petition (TCP, Terminal -> Depot)
# ----------------------------------------------------------------------------
def build_petition(citizen_name, petition_text):
    """Build a petition packet. The text must encode to 1..1024 UTF-8 bytes."""
    text_bytes = petition_text.encode("utf-8")
    if not 1 <= len(text_bytes) <= MAX_PETITION_BYTES:
        raise ValueError(f"petition must be 1..{MAX_PETITION_BYTES} bytes, got {len(text_bytes)}")
    header = struct.pack(PETITION_HEADER_FORMAT, MAGIC_COOKIE, MSG_TYPE_PETITION,
                         encode_name(citizen_name), len(text_bytes))
    return header + text_bytes


def read_petition(sock):
    """Read one petition from a TCP socket. Returns (citizen_name, petition_text).

    Reads the fixed header first, validates it, then reads exactly as many text
    bytes as the length field says.
    """
    header = recv_exact(sock, PETITION_HEADER_SIZE)
    cookie, msg_type, raw_name, text_len = struct.unpack(PETITION_HEADER_FORMAT, header)
    if cookie != MAGIC_COOKIE:
        raise ProtocolError(f"bad magic cookie 0x{cookie:08x}")
    if msg_type != MSG_TYPE_PETITION:
        raise ProtocolError(f"not a petition (type 0x{msg_type:x})")
    if not 1 <= text_len <= MAX_PETITION_BYTES:
        raise ProtocolError(f"bad petition length {text_len}")
    text = decode_text(recv_exact(sock, text_len))
    return decode_name(raw_name), text


# ----------------------------------------------------------------------------
# Verdict (TCP, Depot -> Terminal)
# ----------------------------------------------------------------------------
def build_verdict(result, rival_name, rationale):
    """Build a verdict packet. The rationale has a 2-byte length, so cap it at 65535 bytes."""
    if result not in (RESULT_DENIED, RESULT_GRANTED, RESULT_UNAVAILABLE):
        raise ProtocolError("unknown verdict result")
    # Never cut a UTF-8 character in the middle of its bytes.
    text_bytes = rationale.encode("utf-8")[:0xFFFF]
    text_bytes = text_bytes.decode("utf-8", errors="ignore").encode("utf-8")
    header = struct.pack(VERDICT_HEADER_FORMAT, MAGIC_COOKIE, MSG_TYPE_VERDICT, result,
                         encode_name(rival_name), len(text_bytes))
    return header + text_bytes


def read_verdict(sock):
    """Read one verdict from a TCP socket. Returns (result, rival_name, rationale)."""
    header = recv_exact(sock, VERDICT_HEADER_SIZE)
    cookie, msg_type, result, raw_name, text_len = struct.unpack(VERDICT_HEADER_FORMAT, header)
    if cookie != MAGIC_COOKIE:
        raise ProtocolError(f"bad magic cookie 0x{cookie:08x}")
    if msg_type != MSG_TYPE_VERDICT:
        raise ProtocolError(f"not a verdict (type 0x{msg_type:x})")
    if result not in (RESULT_DENIED, RESULT_GRANTED, RESULT_UNAVAILABLE):
        raise ProtocolError(f"unknown result 0x{result:x}")
    # Another team may cut a character in half; the result is still valid, so show it.
    rationale = recv_exact(sock, text_len).decode("utf-8", errors="replace")
    return result, decode_name(raw_name), rationale
