#!/usr/bin/env python3
"""
mock_overseer.py - A fake Overseer for testing at home (the real one only
works in the lab). Picks a random winner after a short delay.
Not part of the submission.

Usage: python3 mock_overseer.py [port]   then run depot.py --overseer http://127.0.0.1:8000
"""

import json
import random
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

THINK_SECONDS = 3


class MockOverseer(BaseHTTPRequestHandler):
    def _reply(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/health":
            self._reply(200, {"status": "online"})
        else:
            self._reply(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/adjudicate":
            return self._reply(404, {"error": "not found"})
        length = int(self.headers.get("Content-Length", 0))
        try:
            petitions = json.loads(self.rfile.read(length))["petitions"]
            assert len(petitions) == 2
        except (ValueError, KeyError, AssertionError):
            return self._reply(400, {"error": "bad request"})
        time.sleep(THINK_SECONDS)
        winner = random.randint(0, 1)
        self._reply(200, {"winner": winner,
                          "rationale": f"Petition {winner} was slightly less pathetic "
                                       f"than petition {1 - winner}."})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    print(f"Mock Overseer on http://127.0.0.1:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), MockOverseer).serve_forever()
