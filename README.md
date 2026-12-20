# Concurrent Client–Server Networking System

A Python client–server application developed for a computer networks hackathon. It combines UDP service discovery, a custom binary protocol over TCP, multithreaded pairing, and integration with an external HTTP adjudication service.

## Architecture

```text
Terminal A ────── TCP petition ──────┐
    ▲                              │
    │  UDP offer                   ▼
    │ (broadcast)                Depot ── HTTP POST /adjudicate ──► Overseer
    │                              │       ◄── JSON verdict ───────┘
Terminal B ────── TCP petition ──────┘
    ▲                              │
    └────── TCP verdict ───────────┘   (one result per Terminal)
```

The Depot announces its TCP service once per second. Terminals discover an offer on UDP port 13137, connect over TCP, and submit a length-prefixed UTF-8 petition. The Depot pairs submissions, consults the Overseer by HTTP, and sends individual verdicts. If no rival arrives within 30 seconds, it pairs the waiting petition with a fallback rival.

## Technical highlights

- **Wire protocol:** network-byte-order packet headers, magic-cookie validation, bounded message lengths, UTF-8 field handling, exact TCP reads.
- **Concurrency:** one thread per connected Terminal, synchronized pairing, separate UDP broadcaster and a configurable cap on simultaneous HTTP adjudications (four by default).
- **Resilience:** timeouts, malformed packet rejection, safe socket cleanup, HTTP error-body/status/header inspection, bounded retries for service unavailability and rate limits, and unavailable verdicts (`0xF`).
- **Terminal UI:** panels, colors, a waiting spinner, session statistics, and short in-memory petition history. UI code is separate from networking.
- **Testing:** standard-library unit and loopback integration tests; a local mock HTTP service.

## Repository structure

```text
protocol.py          Shared packet encoding, decoding and validation
terminal.py          UDP discovery and TCP client
depot.py             Concurrent TCP server, pairing and UDP advertising
ui.py                User interface, no network access
overseer_client.py   HTTP service adapter and retry policy
best-petition.txt    Course demonstration input
worst-petition.txt   Fallback petition
tests/
  mock_overseer.py   Local standalone mock HTTP server
  test_depot.py      Concurrent integration tests
  test_protocol.py   Wire format and discovery tests
  test_overseer.py   HTTP errors and retry tests
  test_ui.py         Input and output tests
```

## Run locally

Requires Python 3. No third-party dependencies.

Open separate terminals from the repository root:

```bash
python3 tests/mock_overseer.py
python3 depot.py --name PacketRelay --overseer http://127.0.0.1:8000 --workers 4
python3 terminal.py --depot PacketRelay
python3 terminal.py --depot PacketRelay
```

Enter a citizen name and a petition in each Terminal. To choose any available Depot, omit `--depot`.

In the course lab, omit the local `--overseer` option to use the default service address. Choose a worker limit that is consistent with the actual service's rate limits; `--workers 1` serializes adjudication without blocking new client admissions.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Tests exercise packet sizes and bytes, malformed datagrams, truncated TCP reads, fragmented/coalesced messages, UTF-8 boundaries, multiple UDP listeners, 20 simultaneous Terminals, maximum HTTP concurrency, fallback pairing, unavailable service, recovery/retry handling, and CLI statistics. The mock service runs on localhost.

## Validation scope

Local results do not establish compatibility with other teams or the real lab Overseer. Packet captures with `tcpdump`, sustained idle CPU usage in the lab, and actual cross-team interoperability remain to be checked. A Terminal that disconnects after sending a complete petition may still be paired; its failed verdict delivery is handled independently.

The four-slot limit is a concurrency cap, not a requests-per-minute limiter. For HTTP 429 and 503 responses, the adapter honors a valid Retry-After value within its retry budget; if it exceeds the budget, it returns an unavailable result instead of retrying early. Ambiguous timeouts after a POST are not automatically replayed.

**Project status:** course work in progress. Local tests have passed; full laboratory and cross-team validation remains pending.
