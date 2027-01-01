#!/usr/bin/env python3
"""Terminal client: UDP discovery, TCP petitions, and a network-free UI."""

import argparse
import re
import socket
import time

import protocol
import ui

UDP_RECEIVE_BUFFER = 65535
TCP_CONNECT_TIMEOUT = 5
DISCOVERY_TIMEOUT = 20
VERDICT_TIMEOUT = 300
HARSH_WORDS = {"pathetic", "weak", "worthless", "useless", "lazy", "selfish", "greedy",
               "pointless", "absurd", "disgrace", "waste", "fails", "failed", "nothing",
               "unworthy", "irrelevant", "empty", "lacks", "worst"}


def open_offer_socket():
    """Allow several Terminals on the same machine to listen for UDP broadcasts."""
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        udp.bind(("", protocol.OFFER_UDP_PORT))
        return udp
    except OSError:
        udp.close()
        raise


def find_depot(udp, preferred_name=""):
    """Ignore unrelated datagrams and wait for a valid compatible offer."""
    deadline = time.monotonic() + DISCOVERY_TIMEOUT
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("No matching Depot offer received")
        udp.settimeout(remaining)
        data, (ip, _) = udp.recvfrom(UDP_RECEIVE_BUFFER)
        try:
            tcp_port, depot_name = protocol.parse_offer(data)
        except protocol.ProtocolError:
            continue
        if preferred_name and preferred_name.casefold() != depot_name.casefold():
            continue
        return ip, tcp_port, depot_name


def request_verdict(ip, tcp_port, citizen, petition, *, show_progress=False):
    """Send one complete petition and read one verdict using a bounded TCP wait."""
    with socket.create_connection((ip, tcp_port), timeout=TCP_CONNECT_TIMEOUT) as tcp:
        tcp.sendall(protocol.build_petition(citizen, petition))
        tcp.settimeout(VERDICT_TIMEOUT)
        if show_progress:
            ui.show_sent(citizen, petition)
            with ui.Spinner("Waiting for a rival and the Overseer's verdict (they never answer emails)..."):
                return protocol.read_verdict(tcp)
        return protocol.read_verdict(tcp)


def harshness(rationale):
    """Score a rationale: first by its number of harsh words, then by its length."""
    words = re.findall(r"[a-z]+", rationale.lower())
    return sum(word in HARSH_WORDS for word in words), len(rationale)


class TerminalStats:
    """Track completed decisions, errors, response time and in-session history."""

    def __init__(self):
        self.wins = self.total = self.errors = 0
        self.wait_sum = 0.0
        self.harshest = ""
        self.entries = []

    @property
    def win_rate(self):
        return 100 * self.wins / self.total if self.total else 0.0

    @property
    def average_wait(self):
        return self.wait_sum / self.total if self.total else 0.0

    @property
    def rank(self):
        return "Veteran" if self.total >= 5 else "New arrival"

    def remember(self, petition, won):
        """Save a petition for reuse. won is True, False, or None if undecided."""
        self.entries.append({"text": petition, "won": won})
        # Keep a bounded in-memory history; nothing is written to disk.
        self.entries = self.entries[-10:]

    def record_failure(self, petition):
        """Count a failed round and keep its petition, so it can be sent again."""
        self.errors += 1
        self.remember(petition, None)

    def record(self, result, petition, rationale, seconds):
        """Update the statistics after a verdict packet arrived."""
        if result == protocol.RESULT_UNAVAILABLE:
            self.record_failure(petition)
            return
        won = result == protocol.RESULT_GRANTED
        self.total += 1
        self.wins += won
        self.wait_sum += seconds
        self.remember(petition, won)
        if not won:
            self.harshest = max(self.harshest, rationale, key=harshness)


def main():
    parser = argparse.ArgumentParser(description="Concurrent networking Terminal")
    parser.add_argument("--depot", default="", help="Optional preferred Depot name")
    args = parser.parse_args()
    ui.prepare_output()
    ui.show_welcome()
    stats = TerminalStats()
    citizen = ui.ask_citizen()

    while True:
        ui.show_step(1)
        petition = ui.ask_petition(stats.entries)
        ui.show_step(2)
        ui.show_started(args.depot)
        try:
            # A fresh socket per round avoids stale offers without a drain loop.
            with open_offer_socket() as udp:
                with ui.Spinner("Listening for Depot offers (still faster than our survey)..."):
                    ip, port, name = find_depot(udp, args.depot)
            ui.show_offer(name, ip)
            ui.show_step(3)
            started = time.monotonic()
            result, rival, rationale = request_verdict(ip, port, citizen, petition, show_progress=True)
        except (OSError, protocol.ProtocolError, protocol.ConnectionClosedError) as err:
            stats.record_failure(petition)
            ui.show_error(err)
            ui.show_statistics(stats)
            continue

        seconds = time.monotonic() - started
        stats.record(result, petition, rationale, seconds)
        ui.show_verdict(result, rival, rationale, seconds)
        ui.show_statistics(stats)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nTerminal stopped. WhatsApp and email are officially closed. Petitions will be accepted later.")
