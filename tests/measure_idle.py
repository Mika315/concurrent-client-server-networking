"""Optional Linux/Unix-style local idle CPU observation, not a lab benchmark."""

import contextlib
import io
import socket
import threading
import time
from unittest.mock import patch

import depot
import protocol
import terminal


def main():
    # Keep traffic on loopback; force an actual waiting Terminal and idle Depot.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with patch.object(protocol, "OFFER_UDP_PORT", port), \
            patch.object(depot, "BROADCAST_ADDRESS", "127.255.255.255"), \
            contextlib.redirect_stdout(io.StringIO()):
        server = depot.Depot("IdleTest", 0, "http://127.0.0.1:1")
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        # No peer or judge replies during this measurement.
        try:
            with terminal.open_offer_socket() as udp:
                ip, tcp_port, name = terminal.find_depot(udp, "IdleTest")
            with socket.create_connection((ip, tcp_port), timeout=5) as client:
                client.sendall(protocol.build_petition("IdleClient", "test"))
                time.sleep(0.1)
                wall_start = time.monotonic()
                cpu_start = time.process_time()
                time.sleep(3)
                wall_elapsed = time.monotonic() - wall_start
                cpu_percent = 100 * (time.process_time() - cpu_start) / wall_elapsed
        finally:
            server.close()
            thread.join(2)
    print(f"Local process CPU (Depot + waiting client, {wall_elapsed:.1f}s): {cpu_percent:.3f}%")
    print("This is an observation, not a substitute for the course lab measurement.")


if __name__ == "__main__":
    main()
