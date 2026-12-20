#!/usr/bin/env python3
"""
test_depot.py - Tests that the Depot's threads really let it serve many
Terminals at the same time.

What is checked:
  1. Many Terminals at once: 20 Terminals connect together, all of them are
     paired and all get a verdict. Every pair has one GRANTED and one DENIED,
     and each Terminal's rival is the other member of its pair.
  2. Overseer calls run in parallel: the fake Overseer counts how many requests
     it is handling at the same moment, and the total time reflects bounded concurrent batches rather than serial calls.
  3. A slow Overseer does not block new Terminals: while one pair waits for a
     slow verdict, a new pair connects, and its verdict also arrives on time.
  4. The odd one out: with 3 Terminals, two are paired and the third gets the
     fake rival after the waiting time (shortened here to 2 seconds).
  5. Overseer down: every Terminal gets result 0xF and the Depot keeps running.

Runs on a laptop, without the lab: it starts its own fake Overseer on
127.0.0.1. Python 3 standard library only.

Usage (from the repository root):
    python3 -m unittest discover -s tests -v
Set VERBOSE=1 to see the Depot's log lines.
"""

import errno
import json
import struct
import os
import socket
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import Mock, patch

# Import the actual submission modules, not duplicate test copies.
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "submission"))

import depot
import protocol

# ----------------------------------------------------------------------------
# Constants
# ----------------------------------------------------------------------------
OVERSEER_DELAY = 1.5          # seconds the fake Overseer "thinks" per request
SHORT_RIVAL_WAIT = 2          # instead of 30 seconds, so the test is quick
CLIENT_TIMEOUT = 20           # a test Terminal gives up after this long
MANY_TERMINALS = 20           # must be even, so everyone gets a real rival


# ----------------------------------------------------------------------------
# A fake Overseer that also measures concurrency
# ----------------------------------------------------------------------------
class FakeOverseer:
    """An HTTP Overseer on a free local port. Petition 0 always wins, so the
    test knows who should get GRANTED. Counts the most requests it handled at
    the same time."""

    def __init__(self, delay):
        self.delay = delay
        self.lock = threading.Lock()
        self.active = 0
        self.max_active = 0
        self.requests = 0
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):   # keep the test output clean
                pass

            def _reply(self, status, body):
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self._reply(200, {"status": "online"})

            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                json.loads(self.rfile.read(length))
                with owner.lock:
                    owner.requests += 1
                    owner.active += 1
                    owner.max_active = max(owner.max_active, owner.active)
                time.sleep(owner.delay)
                with owner.lock:
                    owner.active -= 1
                self._reply(200, {"winner": 0,
                                  "rationale": "Petition 0 beats petition 1."})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


def free_port_url():
    """A URL where nothing is listening (an Overseer that is down)."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return f"http://127.0.0.1:{port}"


# ----------------------------------------------------------------------------
# A minimal test Terminal
# ----------------------------------------------------------------------------
def run_terminal(port, citizen, text, results, start_barrier=None):
    """Connect to the Depot, send a petition, and store the verdict in results."""
    if start_barrier is not None:
        start_barrier.wait()
    started = time.time()
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=CLIENT_TIMEOUT) as sock:
            sock.sendall(protocol.build_petition(citizen, text))
            result, rival, rationale = protocol.read_verdict(sock)
        results[citizen] = {"result": result, "rival": rival, "rationale": rationale,
                            "seconds": time.time() - started}
    except Exception as err:   # record the failure; the test reports it
        results[citizen] = {"error": repr(err)}


def run_terminals(port, names):
    """Start one thread per Terminal, all released together. Returns results."""
    results = {}
    barrier = threading.Barrier(len(names))
    threads = [threading.Thread(target=run_terminal,
                                args=(port, name, f"petition of {name}", results, barrier))
               for name in names]
    for t in threads:
        t.start()
    for t in threads:
        t.join(CLIENT_TIMEOUT + 5)
    return results


# ----------------------------------------------------------------------------
# The tests
# ----------------------------------------------------------------------------
class DepotConcurrencyTest(unittest.TestCase):

    def setUp(self):
        # Make the test quick and quiet, and put everything back afterwards.
        self.saved = (depot.RIVAL_WAIT_SECONDS, depot.log,
                      depot.DEFAULT_RETRY_DELAY)
        depot.RIVAL_WAIT_SECONDS = SHORT_RIVAL_WAIT
        depot.DEFAULT_RETRY_DELAY = 0.1
        if not os.environ.get("VERBOSE"):
            depot.log = lambda message: None
        # Integration tests must not send offers into the shared lab network.
        broadcast = patch.object(depot, "BROADCAST_ADDRESS", "127.255.255.255")
        broadcast.start()
        self.addCleanup(broadcast.stop)
        self.overseer = FakeOverseer(OVERSEER_DELAY)

    def tearDown(self):
        (depot.RIVAL_WAIT_SECONDS, depot.log,
         depot.DEFAULT_RETRY_DELAY) = self.saved
        self.overseer.stop()

    def start_depot(self, overseer_url):
        """Start a real Depot (offer thread + accept loop) on a free port."""
        d = depot.Depot("TestDepot", 0, overseer_url)
        thread = threading.Thread(target=d.run, name="depot-main", daemon=True)
        thread.start()
        def stop():
            d.close()
            thread.join(2)
        self.addCleanup(stop)
        return d

    def assert_no_errors(self, results, expected_count):
        errors = {n: r["error"] for n, r in results.items() if "error" in r}
        self.assertEqual(errors, {}, f"some Terminals failed: {errors}")
        self.assertEqual(len(results), expected_count)

    # 1 + 2 ------------------------------------------------------------------
    def test_many_terminals_at_once(self):
        d = self.start_depot(self.overseer.url)
        names = [f"Citizen{i:02d}" for i in range(MANY_TERMINALS)]

        started = time.time()
        results = run_terminals(d.tcp_port, names)
        elapsed = time.time() - started

        self.assert_no_errors(results, MANY_TERMINALS)
        pairs = MANY_TERMINALS // 2
        self.assertEqual(self.overseer.requests, pairs, "one Overseer call per pair")

        # Each Terminal's rival points back at it, and the pair has one winner.
        for name, r in results.items():
            rival = results[r["rival"]]
            self.assertEqual(rival["rival"], name, f"{name} and {r['rival']} are not a pair")
            self.assertEqual({r["result"], rival["result"]},
                             {protocol.RESULT_GRANTED, protocol.RESULT_DENIED})
        self.assertEqual(sum(r["result"] == protocol.RESULT_GRANTED
                             for r in results.values()), pairs)

        # Parallel, not one after another: serial would take pairs * delay.
        print(f"\n  {MANY_TERMINALS} Terminals in {elapsed:.1f}s "
              f"(serial would be {pairs * OVERSEER_DELAY:.0f}s), "
              f"up to {self.overseer.max_active} Overseer calls at once")
        self.assertGreater(self.overseer.max_active, 1)
        self.assertLessEqual(self.overseer.max_active, depot.DEFAULT_WORKERS)
        self.assertLess(elapsed, pairs * OVERSEER_DELAY * 0.75)

    # 3 ----------------------------------------------------------------------
    def test_slow_overseer_does_not_block_new_terminals(self):
        d = self.start_depot(self.overseer.url)
        results = {}
        first = [threading.Thread(target=run_terminal,
                                  args=(d.tcp_port, n, "first pair", results))
                 for n in ("Early1", "Early2")]
        for t in first:
            t.start()
        time.sleep(OVERSEER_DELAY / 3)          # the first pair is now with the Overseer

        late = run_terminals(d.tcp_port, ["Late1", "Late2"])
        for t in first:
            t.join(CLIENT_TIMEOUT)
        results.update(late)

        self.assert_no_errors(results, 4)
        # The late pair waited about one Overseer delay, not two.
        for name in ("Late1", "Late2"):
            self.assertLess(results[name]["seconds"], 1.8 * OVERSEER_DELAY,
                            f"{name} was blocked behind the first pair")

    # 4 ----------------------------------------------------------------------
    def test_odd_one_out_gets_fake_rival(self):
        d = self.start_depot(self.overseer.url)
        results = run_terminals(d.tcp_port, ["Odd1", "Odd2", "Odd3"])

        self.assert_no_errors(results, 3)
        fake = [n for n, r in results.items() if r["rival"] == depot.FAKE_RIVAL_NAME]
        self.assertEqual(len(fake), 1, "exactly one Terminal should get the fake rival")
        lonely = results[fake[0]]
        self.assertGreaterEqual(lonely["seconds"], SHORT_RIVAL_WAIT,
                                "the fake rival came before the waiting time ended")
        # The lonely petition is petition 0, and the fake Overseer lets it win.
        self.assertEqual(lonely["result"], protocol.RESULT_GRANTED)
        self.assertEqual(d.stats.fake_rivals, 1)

    def test_mid_packet_disconnect_does_not_stop_depot(self):
        d = self.start_depot(self.overseer.url)
        with socket.create_connection(("127.0.0.1", d.tcp_port)) as sock:
            sock.sendall(protocol.build_petition("Broken", "hello")[:-2])
        results = run_terminals(d.tcp_port, ["Healthy1", "Healthy2"])
        self.assert_no_errors(results, 2)
        self.assertEqual(d.stats.terminals_served, 2)
        self.assertEqual(self.overseer.requests, 1)

    # 5 ----------------------------------------------------------------------
    def test_overseer_down_gives_0xF(self):
        d = self.start_depot(free_port_url())
        results = run_terminals(d.tcp_port, ["Down1", "Down2", "Down3", "Down4"])

        self.assert_no_errors(results, 4)
        for name, r in results.items():
            self.assertEqual(r["result"], protocol.RESULT_UNAVAILABLE, name)
        self.assertEqual(d.stats.overseer_failures, 2)

        # The Depot is still alive and accepts new Terminals afterwards.
        again = run_terminals(d.tcp_port, ["After1", "After2"])
        self.assert_no_errors(again, 2)


    def test_unexpected_adjudication_exception_gives_both_0xF(self):
        d = self.start_depot(self.overseer.url)
        with patch.object(depot, "adjudicate", side_effect=ValueError("malformed verdict")):
            results = run_terminals(d.tcp_port, ["Bad1", "Bad2"])
        self.assert_no_errors(results, 2)
        self.assertTrue(all(r["result"] == 0xF for r in results.values()))
        self.assertEqual(d.stats.overseer_failures, 1)
        again = run_terminals(d.tcp_port, ["Good1", "Good2"])
        self.assert_no_errors(again, 2)
        self.assertEqual({r["result"] for r in again.values()}, {0, 1})

    def test_independent_wire_clients_against_depot(self):
        d = self.start_depot(self.overseer.url)
        # Do not use our packet builder or parser: emulate two external clients.
        with socket.create_connection(("127.0.0.1", d.tcp_port), timeout=5) as a, \
                socket.create_connection(("127.0.0.1", d.tcp_port), timeout=5) as b:
            a.sendall(struct.pack("!IB32sH", 0xABCDDCBA, 3, b"PeerA", 3) + b"one")
            b.sendall(struct.pack("!IB32sH", 0xABCDDCBA, 3, b"PeerB", 3) + b"two")
            verdicts = []
            for sock, expected_rival in ((a, b"PeerB"), (b, b"PeerA")):
                with sock.makefile("rb") as stream:
                    cookie, kind, result, rival, length = struct.unpack("!IBB32sH", stream.read(40))
                    self.assertEqual((cookie, kind, rival.rstrip(b"\x00")),
                                     (0xABCDDCBA, 4, expected_rival))
                    self.assertEqual(len(stream.read(length)), length)
                    verdicts.append(result)
            self.assertEqual(set(verdicts), {0, 1})


class AcceptLoopTest(unittest.TestCase):
    def test_transient_accept_failure_waits_and_fatal_failure_stops(self):
        d = depot.Depot("AcceptTest", 0, "http://127.0.0.1:1")
        real_socket = d.server_socket
        fake_socket = Mock()
        fake_socket.accept.side_effect = [OSError(errno.ECONNABORTED, "temporary"),
                                          OSError(errno.EBADF, "permanent")]
        try:
            with patch.object(d, "server_socket", fake_socket), \
                    patch.object(d, "offer_loop"), \
                    patch.object(d.stop_event, "wait", wraps=d.stop_event.wait) as wait:
                with self.assertRaises(OSError):
                    d.run()
                wait.assert_called_once_with(depot.ACCEPT_RETRY_DELAY)
                self.assertEqual(fake_socket.accept.call_count, 2)
                self.assertTrue(d.stop_event.is_set())
        finally:
            real_socket.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
