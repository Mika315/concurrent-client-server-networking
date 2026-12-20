"""Optional Linux/Unix-style local idle CPU observation, not a lab benchmark."""

import contextlib
import io
import socket
import threading
import time
from unittest.mock import patch

# Import the actual submission modules, not duplicate test copies.
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "submission"))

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
                # Actually wait for a verdict in a separate client thread, not
                # just hold its socket open. No rival arrives during the sample.
                def wait_for_verdict():
                    try:
                        protocol.read_verdict(client)
                    except (OSError, protocol.ConnectionClosedError):
                        pass
                receiver = threading.Thread(target=wait_for_verdict, daemon=True)
                receiver.start()
                try:
                    time.sleep(0.1)
                    if not receiver.is_alive():
                        raise RuntimeError("Client was not waiting at start of sample")
                    wall_start = time.monotonic()
                    cpu_start = time.process_time()
                    time.sleep(3)
                    wall_elapsed = time.monotonic() - wall_start
                    cpu_percent = 100 * (time.process_time() - cpu_start) / wall_elapsed
                    if not receiver.is_alive():
                        raise RuntimeError("Client stopped waiting during the sample")
                finally:
                    client.shutdown(socket.SHUT_RDWR)
                    receiver.join(2)
        finally:
            server.close()
            thread.join(2)
    print(f"Local process CPU (Depot + waiting client, {wall_elapsed:.1f}s): {cpu_percent:.3f}%")
    print("This is a local sample, not a substitute for the course lab measurement.")
    # Exit nonzero if the local sample exceeds the assignment's threshold.
    return 0 if cpu_percent <= 1.0 else 1


if __name__ == "__main__":
    sys.exit(main())
