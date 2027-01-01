#!/usr/bin/env python3
"""
depot.py - The Depot (server).

Threads:
  * offer thread   - broadcasts a UDP offer once every second.
  * accept thread  - the main thread; accepts TCP connections from Terminals.
  * client threads - one per connected Terminal; reads its petition and waits
                     for a rival.
  * adjudication   - bounded concurrent HTTP calls in client threads, so slow
                     calls never block the main accept loop.

Pairing: a shared waiting list protected by a lock. When a petition arrives and
someone is already waiting, the two are paired. Otherwise the petition waits up
to RIVAL_WAIT_SECONDS, and then gets paired with a fake rival.


"""

import argparse
import errno
import json
import math
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from datetime import timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from pathlib import Path
from urllib.parse import urlparse

import protocol
import ui

# ----------------------------------------------------------------------------
# Constants
# ----------------------------------------------------------------------------
DEPOT_NAME = "The best Vaad in the world!"              # override with --name
DEFAULT_TCP_PORT = 0                     # 0 = let the OS choose a free port
BROADCAST_ADDRESS = "<broadcast>"        # 255.255.255.255
OFFER_INTERVAL_SECONDS = 1.0
RIVAL_WAIT_SECONDS = 30                  # the spec says at least 30 seconds
PETITION_READ_TIMEOUT = 10               # a Terminal must send its petition within this time
LISTEN_BACKLOG = 32
DEFAULT_WORKERS = 4
WORKER_WAIT_TIMEOUT = 60
ACCEPT_TIMEOUT = 0.5
ACCEPT_RETRY_DELAY = 0.1
# Transient errors must not turn a failing accept() into a spinning loop.
TRANSIENT_ACCEPT_ERRNOS = {
    getattr(errno, name) for name in
    ("EINTR", "EAGAIN", "EWOULDBLOCK", "ECONNABORTED", "EPROTO", "ENOBUFS", "ENOMEM")
    if hasattr(errno, name)
}
VERDICT_SEND_TIMEOUT = 10

FAKE_RIVAL_NAME = "IS Vaad"
WORST_PETITION_FILE = Path(__file__).resolve().with_name("worst-petition.txt")
FAKE_RIVAL_FALLBACK_TEXT = "I'm not hungry, I already ate my neighbour's ration, and I didn't fill out the Vaad's survey."   # used if the file is missing
OVERSEER_DOWN_MESSAGE = "The Overseer could not be reached. No ration was decided."


# ----------------------------------------------------------------------------
# Overseer HTTP communication (formerly overseer_client.py)
# ----------------------------------------------------------------------------
OVERSEER_BASE_URL = "http://172.30.0.1:8000"
ADJUDICATE_PATH = "/adjudicate"
HEALTH_PATH = "/health"
REQUEST_TIMEOUT_SECONDS = 45
MAX_ATTEMPTS = 3
DEFAULT_RETRY_DELAY = 10.0               # 3 attempts survive a restart of about 20 seconds
MAX_RETRY_DELAY = 60.0
# A 150s HTTP retry budget, plus 30s pairing, 60s slot wait and up to
# 20s for the two verdict sends, leaves a margin within the 300s Terminal wait.
# Socket timeouts are per blocking operation, not a hard wall-clock guarantee.
HTTP_TOTAL_TIMEOUT = 150.0
MAX_ERROR_BODY_BYTES = 8192
RETRYABLE_HTTP_STATUSES = {429, 503}
CONNECT_ERRNOS = {errno.ECONNREFUSED, errno.ENETUNREACH, errno.EHOSTUNREACH}


class OverseerUnavailableError(Exception):
    """No valid decision could be obtained."""


def check_health(base_url=OVERSEER_BASE_URL, timeout=5):
    """Check service health without making startup depend on its availability."""
    try:
        with urllib.request.urlopen(base_url + HEALTH_PATH, timeout=timeout) as response:
            body = json.load(response)
            return response.status == 200 and isinstance(body, dict) and body.get("status") == "online"
    except urllib.error.HTTPError as error:
        error.close()
        return False
    except (OSError, ValueError, HTTPException):
        return False


def _retry_delay_from_headers(headers):
    """Parse Retry-After delta seconds or an HTTP date; ignore malformed values."""
    value = headers.get("Retry-After") if headers else None
    if value is None:
        return None
    try:
        delay = float(value)
        if not math.isfinite(delay) or delay < 0:
            return None
    except (TypeError, ValueError):
        try:
            parsed = parsedate_to_datetime(value)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            delay = parsed.timestamp() - time.time()
        except (ValueError, TypeError, OverflowError):
            return None
    if not math.isfinite(delay):
        return None
    return max(0.0, delay)


def _read_error_body(error):
    """Read and close the bounded error body, retaining useful JSON or text."""
    try:
        raw = error.read(MAX_ERROR_BODY_BYTES)
        decoded = raw.decode("utf-8", errors="replace")
        try:
            data = json.loads(decoded)
            if isinstance(data, dict):
                decoded = str(data.get("error", decoded))
        except ValueError:
            pass
        return " ".join(decoded.split())[:500]
    except (OSError, HTTPException):
        return ""
    finally:
        error.close()


def adjudicate(citizen0, text0, citizen1, text1, base_url=OVERSEER_BASE_URL, log=print):
    """POST one pair; retry explicit rate-limit/unavailable or connection-refused errors.

    A timeout after submitting a non-idempotent POST may mean it succeeded;
    do not blindly replay it. The Depot can return the unavailable result.
    """
    body = json.dumps({"petitions": [
        {"citizen": citizen0, "text": text0},
        {"citizen": citizen1, "text": text1},
    ]}).encode("utf-8")
    last_error = "unknown error"
    deadline = time.monotonic() + HTTP_TOTAL_TIMEOUT
    for attempt in range(1, MAX_ATTEMPTS + 1):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        retry_delay = None
        request = urllib.request.Request(base_url + ADJUDICATE_PATH, data=body,
                                         headers={"Content-Type": "application/json"},
                                         method="POST")
        try:
            with urllib.request.urlopen(
                    request, timeout=min(REQUEST_TIMEOUT_SECONDS, remaining)) as response:
                if response.status != 200:
                    raise ValueError(f"expected HTTP 200, got {response.status}")
                verdict = json.load(response)
            if not isinstance(verdict, dict):
                raise ValueError("expected a JSON object")
            winner, rationale = verdict.get("winner"), verdict.get("rationale")
            if type(winner) is not int or winner not in (0, 1) or not isinstance(rationale, str):
                raise ValueError("invalid winner or rationale")
            # Check that the response can actually be sent in the UTF-8 protocol.
            rationale.encode("utf-8")
            return winner, rationale

        except urllib.error.HTTPError as error:
            status = error.code
            header = error.headers.get("Retry-After") if error.headers else None
            suggested = _retry_delay_from_headers(error.headers)
            detail = _read_error_body(error)
            last_error = f"HTTP {status}" + (f": {detail}" if detail else "")
            if header is not None:
                last_error += f" (Retry-After: {header})"
            if status in RETRYABLE_HTTP_STATUSES:
                retry_delay = DEFAULT_RETRY_DELAY if suggested is None else suggested

        except (OSError, HTTPException) as error:
            last_error = f"network error: {error}"
            reason = error.reason if isinstance(error, urllib.error.URLError) else error
            if getattr(reason, "errno", None) in CONNECT_ERRNOS:
                retry_delay = DEFAULT_RETRY_DELAY

        except ValueError as error:
            last_error = f"bad response: {error}"

        log(f"Overseer attempt {attempt}/{MAX_ATTEMPTS}: {last_error}")
        if attempt == MAX_ATTEMPTS or retry_delay is None:
            break
        # Never retry earlier than requested; if the service requests too long
        # a wait, fail this round instead of holding a slot indefinitely.
        if retry_delay > MAX_RETRY_DELAY or retry_delay >= deadline - time.monotonic():
            break
        time.sleep(retry_delay)

    raise OverseerUnavailableError(last_error)


# ----------------------------------------------------------------------------
# Small helpers
# ----------------------------------------------------------------------------
OUTPUT_LOCK = threading.Lock()   # one thread prints at a time, so lines never mix


def show(text):
    """Print one complete text (a log line or a whole panel) from any thread."""
    with OUTPUT_LOCK:
        print(text, flush=True)


def log(message):
    """Print a log line with a timestamp and the thread name (helps debugging in the lab)."""
    show(f"{time.strftime('%H:%M:%S')} [{threading.current_thread().name}] {ui.clean_text(message)}")


def get_local_ip(overseer_url=OVERSEER_BASE_URL):
    """Find the IP address of the interface we use to reach the network.

    connect() on a UDP socket sends nothing; it only makes the OS pick a route.
    """
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        address = urlparse(overseer_url)
        probe.connect((address.hostname, address.port or 80))
        return probe.getsockname()[0]
    except (OSError, ValueError, TypeError):
        return "127.0.0.1"
    finally:
        probe.close()


def load_fake_petition():
    """Read the worst petition from worst-petition.txt, or use a fallback."""
    try:
        with open(WORST_PETITION_FILE, encoding="utf-8") as f:
            text = f.read().strip()
        if 1 <= len(text.encode("utf-8")) <= protocol.MAX_PETITION_BYTES:
            return text
    except (OSError, UnicodeError):
        pass
    return FAKE_RIVAL_FALLBACK_TEXT


def name_the_petitions(rationale, name0, name1):
    """Replace "petition 0" / "petition 1" in the rationale with the citizens' names."""
    names = (name0, name1)
    return re.sub(r"\bpetition ([01])\b",
                  lambda match: names[int(match.group(1))], rationale, flags=re.IGNORECASE)


# ----------------------------------------------------------------------------
# Statistics (shared between threads, so protected by a lock)
# ----------------------------------------------------------------------------
class DepotStats:
    """Counters for a Depot dashboard."""

    def __init__(self):
        self.lock = threading.Lock()
        self.started = time.monotonic()
        self.terminals_served = 0
        self.pairs_judged = 0
        self.fake_rivals = 0
        self.overseer_failures = 0
        self.slowest_verdict = 0.0

    def add(self, field, amount=1):
        with self.lock:
            setattr(self, field, getattr(self, field) + amount)

    def record_verdict_time(self, seconds):
        with self.lock:
            self.slowest_verdict = max(self.slowest_verdict, seconds)

    def snapshot(self):
        """Copy all counters at one moment, for ui.depot_dashboard()."""
        with self.lock:
            return {
                "received": self.terminals_served,
                "judged": self.pairs_judged,
                "fakes": self.fake_rivals,
                "errors": self.overseer_failures,
                "slowest": self.slowest_verdict,
                "uptime": time.monotonic() - self.started,
            }


# ----------------------------------------------------------------------------
# One waiting petition
# ----------------------------------------------------------------------------
class PendingPetition:
    """A petition from one Terminal, waiting to be paired."""

    def __init__(self, conn, address, citizen, text):
        self.conn = conn
        self.address = address
        self.citizen = citizen
        self.text = text
        self.paired = threading.Event()   # set when someone takes this petition


# ----------------------------------------------------------------------------
# The Depot
# ----------------------------------------------------------------------------
class Depot:
    def __init__(self, name, tcp_port, overseer_url, workers=DEFAULT_WORKERS):
        if workers < 1:
            raise ValueError("workers must be positive")
        self.workers = workers
        self.adjudication_slots = threading.BoundedSemaphore(workers)
        self.stop_event = threading.Event()
        self.name = name
        self.overseer_url = overseer_url
        self.stats = DepotStats()
        self.fake_petition = load_fake_petition()

        # Shared waiting list. Only one petition can be waiting at a time: as soon
        # as a second one arrives, they are paired. A list keeps it general.
        self.waiting = []
        self.waiting_lock = threading.Lock()

        # TCP socket that accepts petitions
        self.server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server_socket.bind(("", tcp_port))
        self.server_socket.listen(LISTEN_BACKLOG)
        self.server_socket.settimeout(ACCEPT_TIMEOUT)
        self.tcp_port = self.server_socket.getsockname()[1]

    # --- offers -------------------------------------------------------------
    def offer_loop(self):
        """Broadcast an offer once every second, forever."""
        offer = protocol.build_offer(self.tcp_port, self.name)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            while not self.stop_event.is_set():
                try:
                    udp.sendto(offer, (BROADCAST_ADDRESS, protocol.OFFER_UDP_PORT))
                except OSError as err:
                    log(f"failed to send offer: {err}")
                self.stop_event.wait(OFFER_INTERVAL_SECONDS)

    # --- per-Terminal thread ------------------------------------------------
    def handle_terminal(self, conn, address):
        """Read one petition, then pair it with a rival (real or fake)."""
        try:
            conn.settimeout(PETITION_READ_TIMEOUT)
            citizen, text = protocol.read_petition(conn)
            conn.settimeout(VERDICT_SEND_TIMEOUT)
        except (protocol.ProtocolError, protocol.ConnectionClosedError,
                socket.timeout, OSError) as err:
            log(f"bad petition from {address[0]}: {err}")
            conn.close()
            return

        log(f"petition from {citizen!r} at {address[0]} ({len(text.encode())} bytes)")
        self.stats.add("terminals_served")
        me = PendingPetition(conn, address, citizen, text)

        # Try to find a rival that is already waiting
        with self.waiting_lock:
            if self.waiting:
                rival = self.waiting.pop(0)
                rival.paired.set()
            else:
                rival = None
                self.waiting.append(me)

        if rival is not None:
            self.judge_pair(rival, me)
            return

        # Nobody yet: wait for someone to pick us up, or time out
        if me.paired.wait(RIVAL_WAIT_SECONDS):
            return   # another thread paired us and will send our verdict

        with self.waiting_lock:
            if me.paired.is_set():
                return   # paired just as the timer ran out
            self.waiting.remove(me)
        log(f"no rival for {citizen!r} after {RIVAL_WAIT_SECONDS}s, using a fake rival")
        self.stats.add("fake_rivals")
        self.judge_pair(me, None)
        # A fully sent petition may still be adjudicated if its Terminal later
        # disconnects; send_verdict isolates that failed delivery.

    # --- judging ------------------------------------------------------------
    def judge_pair(self, first, second):
        """Ask the Overseer about a pair and send each Terminal its verdict.

        second is None for a fake rival. Runs in the calling client thread,
        which is already separate from the accept loop and the offer thread.
        """
        name0, text0 = first.citizen, first.text
        if second is None:
            name1, text1 = FAKE_RIVAL_NAME, self.fake_petition
        else:
            name1, text1 = second.citizen, second.text

        log(f"asking the Overseer: {name0!r} vs {name1!r}. The Overseer is thinking...")
        started = time.monotonic()
        try:
            # Waiting for a slot blocks the client thread, not the accept loop.
            if not self.adjudication_slots.acquire(timeout=WORKER_WAIT_TIMEOUT):
                raise OverseerUnavailableError("All adjudication slots are busy")
            try:
                winner, rationale = adjudicate(
                    name0, text0, name1, text1, base_url=self.overseer_url, log=log)
            finally:
                self.adjudication_slots.release()
            rationale = name_the_petitions(rationale, name0, name1)
            results = (protocol.RESULT_GRANTED if winner == 0 else protocol.RESULT_DENIED,
                       protocol.RESULT_GRANTED if winner == 1 else protocol.RESULT_DENIED)
            self.stats.add("pairs_judged")
            self.stats.record_verdict_time(time.monotonic() - started)
            log(f"verdict: {name0 if winner == 0 else name1!r} wins "
                f"({time.monotonic() - started:.1f}s)")
        except Exception as err:
            # An unexpected response or job failure must still release both clients.
            log(f"Overseer unavailable: {err}")
            self.stats.add("overseer_failures")
            rationale = OVERSEER_DOWN_MESSAGE
            results = (protocol.RESULT_UNAVAILABLE, protocol.RESULT_UNAVAILABLE)

        self.send_verdict(first, results[0], name1, rationale)
        if second is not None:
            self.send_verdict(second, results[1], name0, rationale)
        show(ui.depot_dashboard(self.stats.snapshot()))

    def send_verdict(self, pending, result, rival_name, rationale):
        """Send one verdict packet and close the connection. A Terminal that has
        already left must not crash the Depot."""
        try:
            pending.conn.sendall(protocol.build_verdict(result, rival_name, rationale))
        except (OSError, protocol.ProtocolError, UnicodeError) as err:
            log(f"could not send verdict to {pending.citizen!r}: {err}")
        finally:
            pending.conn.close()

    # --- main loop ----------------------------------------------------------
    def close(self):
        """Stop admission and announcements; used by shutdown and local tests."""
        self.stop_event.set()
        self.server_socket.close()

    def run(self):
        print(ui.depot_banner(self.name), flush=True)
        print(f"Depot started, listening on IP address {get_local_ip(self.overseer_url)} "
              f"(TCP port {self.tcp_port}; {self.workers} adjudication slots)", flush=True)
        offers = threading.Thread(target=self.offer_loop, name="offers", daemon=True)
        offers.start()
        try:
            while not self.stop_event.is_set():
                try:
                    conn, address = self.server_socket.accept()
                except socket.timeout:
                    continue
                except OSError as err:
                    if self.stop_event.is_set():
                        break
                    if err.errno in TRANSIENT_ACCEPT_ERRNOS:
                        log(f"temporary accept failure: {err}")
                        self.stop_event.wait(ACCEPT_RETRY_DELAY)
                        continue
                    # A permanent socket failure is not recoverable here.
                    log(f"permanent accept failure: {err}")
                    raise
                threading.Thread(target=self.handle_terminal, args=(conn, address),
                                 name=f"terminal-{address[0]}:{address[1]}", daemon=True).start()
        finally:
            self.close()
            offers.join(timeout=OFFER_INTERVAL_SECONDS + 1)


def main():
    parser = argparse.ArgumentParser(description="Ration Depot (server)")
    parser.add_argument("--name", default=DEPOT_NAME, help="Depot name sent in offers")
    parser.add_argument("--port", type=int, default=DEFAULT_TCP_PORT, help="TCP port (0 = any)")
    parser.add_argument("--overseer", default=OVERSEER_BASE_URL,
                        help="Overseer base URL")
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS,
                        help="Maximum simultaneous Overseer calls")
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers must be positive")
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")
    if not args.name.strip():
        parser.error("--name must not be empty")

    ui.prepare_output()
    if not check_health(args.overseer):
        log("warning: the Overseer did not answer /health; starting anyway")
    try:
        Depot(args.name, args.port, args.overseer, workers=args.workers).run()
    except KeyboardInterrupt:
        print("\nDepot stopped. WhatsApp and email are officially closed. Petitions will be accepted later.")


if __name__ == "__main__":
    main()
